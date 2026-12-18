(() => {
  'use strict';
  if (window.__biggyBrandLoaded) return;
  window.__biggyBrandLoaded = true;

  const DOC_TITLE = 'Biggy — Local Fleet Coordinator';
  const ROLE = 'Local Fleet Coordinator';
  const BRAND = 'Biggy';
  const PLACEHOLDER = 'Message Biggy…';
  const IWO_CLASS = 'biggy-brand-iwo';
  const BODY_CLASS = 'biggy-brand';
  const PTT_PROXY = '/api/extensions/biggy-brand/sidecar';
  const ARGUS_RAG_INGEST_PROXY = '/api/biggy/rag';
  const GUI_ID = 'biggy';
  const PROFILE_ID = 'biggy';
  const PTT_INSTANCE = 'biggy';
  // Reuse the content-version on this loader for every asset it injects.
  // Keeping a separate hand-maintained value here allowed Chrome to serve an
  // older pet controller even after biggy-brand.js itself had been refreshed.
  const BRAND_ASSET_VERSION = (() => {
    try {
      return new URL(document.currentScript?.src || '', document.baseURI)
        .searchParams.get('v') || '';
    } catch (_) {
      return '';
    }
  })();
  const BUILD_ID = BRAND_ASSET_VERSION || 'biggy-runtime';
  // Must track brand's own ?v= — a fixed calendar stamp left Open-saved on a
  // stale ES module that silently rejected /api/presentation/file/….
  const documentViewerReady = import(
    `/static/biggy-document-viewer.js?v=${encodeURIComponent(BUILD_ID)}-inline-rag-pdf-96c4ab83e3c4eb01`
  );
  window.__biggyDocumentViewerReady = documentViewerReady;
  documentViewerReady.catch(() => {});
  const ARGUS_SYNC_STORAGE_KEY = 'biggy:argus-speech-sync:v1';
  const ARGUS_RAG_PANEL_STORAGE_KEY = 'biggy:argus-rag-panel-visible:v1';
  const V6_HEALTH_PATH = '/api/biggy/v6/health';
  const V6_CHAT_PATH = '/api/biggy/v6/chat';
  const V6_WORLD_PATH = '/api/biggy/v6/world';
  const V6_WORLD_TREE_PATH = '/api/biggy/v6/world/tree';
  const V6_WORLD_STATUS_PATH = '/api/biggy/v6/world/status';
  const V6_WORLD_RETRY_PATH = '/api/biggy/v6/world/retry';
  const V6_WORLD_DISPOSITION_PATH = '/api/biggy/v6/world/disposition';
  const HERMES_RAIL_PANELS = Object.freeze([
    ['chat', 'CHAT'],
    ['tasks', 'TASKS'],
    ['kanban', 'KANBAN'],
    ['skills', 'SKILLS'],
    ['memory', 'MEMORY'],
    ['workspaces', 'SPACES'],
    ['profiles', 'PROFILES'],
    ['todos', 'TODOS'],
    ['insights', 'INSIGHTS'],
    ['logs', 'LOGS'],
    ['settings', 'SETTINGS'],
  ]);
  // Native ARGUS Vision control surfaces. Allowlist matches the established
  // V7/Workspace panel contract (overview/vision/focus/gestures/guidance/control).
  // Visual Capture embeds the live Workspace capture surface in-place (no Planner
  // UI, no new tab). Capture starts only on owner gesture inside that surface.
  const BIGGY_VISION_ORIGIN = 'https://plato.tail061f03.ts.net';
  const BIGGY_VISION_PANELS = Object.freeze([
    Object.freeze({ label: 'Overview', panel: 'overview' }),
    Object.freeze({ label: 'Visual Capture', panel: 'vision' }),
    Object.freeze({ label: 'Focus', panel: 'focus' }),
    Object.freeze({ label: 'Gestures', panel: 'gestures' }),
    Object.freeze({ label: 'Screen Guidance', panel: 'guidance' }),
    Object.freeze({ label: 'Machine Control', panel: 'control' }),
  ]);
  // Camera opens an independent lower-left overlay (not the centered Vision surface).
  const BIGGY_VISION_CAMERA_ENTRY = Object.freeze({ label: 'Camera', panel: 'camera' });
  const BIGGY_VISION_PRESENTATION_ENTRY = Object.freeze({
    label: 'Presentation',
    panel: 'presentation',
  });
  const BIGGY_VISION_MENU_ENTRIES = Object.freeze([
    ...BIGGY_VISION_PANELS.slice(0, 2),
    BIGGY_VISION_CAMERA_ENTRY,
    BIGGY_VISION_PRESENTATION_ENTRY,
    ...BIGGY_VISION_PANELS.slice(2),
  ]);
  const BIGGY_VISION_PANEL_IDS = Object.freeze(
    BIGGY_VISION_PANELS.map((entry) => entry.panel),
  );
  // One catalog (Sentinel Network module): Vision keeps no camera list of its own. Network cameras come from the
  // Network catalog and their live state from the Network snapshot, both read through the view-only Sentinel bridge.
  const BIGGY_VISION_NETWORK_CATALOG_URL = '/sentinel/network/api/office/catalog';
  const BIGGY_VISION_NETWORK_SNAPSHOT_URL = '/sentinel/network/api/office/snapshot';
  let biggyVisionNetworkCameras = null; // null until read; then { ok, cameras: [{ id, name, room, address, state }] }
  let biggyVisionNetworkCamerasFetch = null;
  function biggyVisionNetworkEscape(text) {
    return String(text == null ? '' : text).replace(/[&<>"']/g, (c) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));
  }
  function summarizeBiggyVisionNetworkCameras(catalog, snapshot) {
    const assets = Array.isArray(catalog && catalog.assets) ? catalog.assets : [];
    const targets = Array.isArray(snapshot && snapshot.signals && snapshot.signals.targets)
      ? snapshot.signals.targets : [];
    return assets
      .filter((a) => a && a.kind === 'camera' && a.connectionState !== 'disconnected')
      .map((a) => {
        const t = targets.find((x) => x && x.deviceId === a.id && x.group === 'device');
        const state = !t ? 'no address mapped'
          : (t.state === 'up' ? 'answering' : (t.state === 'down' ? 'not answering' : 'not read yet'));
        return {
          id: String(a.id), name: String(a.name || a.id), room: String(a.locationId || '').replace(/-/g, ' '),
          address: t && t.address ? String(t.address) : '', state,
        };
      });
  }
  function refreshBiggyVisionNetworkCameras() {
    if (biggyVisionNetworkCamerasFetch) return biggyVisionNetworkCamerasFetch;
    const read = (url) => fetch(url, { cache: 'no-store', credentials: 'same-origin' }).then((r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    });
    biggyVisionNetworkCamerasFetch = Promise.all([
      read(BIGGY_VISION_NETWORK_CATALOG_URL),
      read(BIGGY_VISION_NETWORK_SNAPSHOT_URL).catch(() => null),
    ])
      .then(([catalog, snapshot]) => {
        if (!catalog || !Array.isArray(catalog.assets)) throw new Error('No catalog');
        biggyVisionNetworkCameras = { ok: true, cameras: summarizeBiggyVisionNetworkCameras(catalog, snapshot) };
      })
      .catch(() => { biggyVisionNetworkCameras = { ok: false, cameras: [] }; })
      .then(() => { biggyVisionNetworkCamerasFetch = null; return biggyVisionNetworkCameras; });
    return biggyVisionNetworkCamerasFetch;
  }
  function visionNetworkCameraRow() {
    const data = biggyVisionNetworkCameras;
    let state = 'checking';
    let detail = 'Reading the Network catalog…';
    if (data && !data.ok) {
      state = 'unavailable';
      detail = 'The Network module could not be read. Vision keeps no camera list of its own.';
    } else if (data && !data.cameras.length) {
      state = 'none';
      detail = 'The Network catalog lists no network cameras.';
    } else if (data) {
      state = `${data.cameras.length} in catalog`;
      detail = `${data.cameras.map((c) => [c.name, c.room, c.address, c.state].filter(Boolean).join(' · ')).join('; ')}. `
        + 'Read from the Network catalog. None is connected to Vision yet.';
    }
    return '<li data-testid="biggy-vision-overview-network-cameras">'
      + '<b>Network cameras</b>'
      + `<span class="biggy-vision-sense-state">${biggyVisionNetworkEscape(state)}</span>`
      + `<small>${biggyVisionNetworkEscape(detail)}</small></li>`;
  }
  // Capture-only Workspace embed — same-origin authenticated proxy; never secrets in URL.
  const BIGGY_VISION_CAPTURE_URL = '/biggy-workspace/?panel=vision&surface=capture';
  // Owner-facing defaults. Vision capability is refreshed from live Workspace/Hermes.
  // Gestures: observational hand recognition opt-in; machine control stays disarmed.
  const ARGUS_VISION_SENSE_STATES = Object.freeze({
    overview: Object.freeze({
      state: 'available',
      detail: 'Vision controls are ready. Select Visual Capture for intake/analyze, Camera for the Smedley OBSBOT preview, or Presentation to record the desktop GUI.',
    }),
    vision: Object.freeze({
      state: 'available',
      detail: 'Checking local analysis… Capture starts only when you press Capture or Intake.',
    }),
    focus: Object.freeze({
      state: 'off',
      detail: 'Focus session is not started. No automatic focus action.',
    }),
    gestures: Object.freeze({
      state: 'off',
      detail: 'Hand observation is off until you press Enable. Uses the Camera feed when it is already running.',
    }),
    guidance: Object.freeze({
      state: 'off',
      detail: 'Screen guidance overlay is off. Guidance never clicks or types.',
    }),
    control: Object.freeze({
      state: 'unavailable',
      detail: 'Machine control stays disarmed in this release. Permissions are not broadened.',
    }),
  });
  let biggyVisionLiveCapability = null;
  let biggyVisionCapabilityFetch = null;
  const VISION_SURFACE_BODY_CLASS = 'argus-vision-surface-active';
  let biggyVisionSurfacePanel = null;
  let biggyVisionSurfaceActive = '';
  let biggyVisionSurfaceBound = false;
  let biggyVisionCaptureFrame = null;
  let cockpitServiceAvailTimer = 0;
  // Central surfaces (VISION menu never opens these):
  // - Open Workspace → same-origin /biggy-workspace/ proxy (Hermes GUI session
  //   + server-to-server owner session mint). Never put secrets in the URL.
  // - Whiteboard → local Whimsical-style board editor (boards in Build Docs/Whiteboard/boards).
  const BIGGY_WORKSPACE_URL = '/biggy-workspace/';
  const BIGGY_VISUAL_WHITEBOARD_URL =
    '/static/biggy-whiteboard/index.html?v=20261204b';
  const PLANNER_WORKSPACE_BODY_CLASS = 'argus-planner-workspace-active';
  let biggyWhiteboardSession = null;
  let biggyPlannerWhiteboardDock = null;
  let biggyWorkshopDock = null;
  let biggyWorkshopOpening = false;
  let biggyPlannerWorkspacePanel = null;
  let biggyPlannerWorkspaceFrame = null;
  let biggyPlannerWorkspaceRestore = null;
  let biggyPlannerWorkspaceBound = false;
  let biggyPlannerWorkspaceKind = '';
  let biggyPlannerHealth = null;
  let biggyPlannerBriefFrame = null;
  let biggyPlannerBriefRestore = null;
  let biggyPlannerBriefMarker = null;
  // The Tools rail is deliberately a launcher, not a second calculator
  // implementation.  These are the same Smedley assets and sidecar contract
  // used by the Smedley engineering surface.
  const SMEDLEY_TOOL_ASSETS = Object.freeze({
    styles: Object.freeze([
      `/static/smedley-tools/smedley-electrical-results.css?v=${BUILD_ID}`,
      `/static/smedley-tools/smedley-engineering.v0.2.5.css?v=${BUILD_ID}`,
    ]),
    scripts: Object.freeze([
      `/static/smedley-tools/voltage-drop-sizing.js?v=${BUILD_ID}`,
      `/static/smedley-tools/smedley-electrical-results.js?v=${BUILD_ID}`,
      `/static/smedley-tools/smedley-live-tools.v0.2.5.js?v=${BUILD_ID}`,
      `/static/smedley-tools/smedley-engineering.v0.2.5.js?v=${BUILD_ID}`,
    ]),
  });
  const ORB_STATES = Object.freeze([
    'offline', 'online', 'thinking', 'speaking', 'tool-running', 'error',
    'listening', 'dispatch', 'working', 'warning', 'success',
  ]);
  const SESSION_STORAGE_KEY = `hermes-gui-session:${GUI_ID}`;
  const PTT_CLIENT_STORAGE_KEY = `hermes-ptt-client:${GUI_ID}`;
  const PTT_CLIENT_ID = (() => {
    try {
      const existing = sessionStorage.getItem(PTT_CLIENT_STORAGE_KEY);
      if (existing) return existing;
      const generated = (crypto && typeof crypto.randomUUID === 'function')
        ? crypto.randomUUID()
        : `${GUI_ID}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
      sessionStorage.setItem(PTT_CLIENT_STORAGE_KEY, generated);
      return generated;
    } catch (_) {
      return `${GUI_ID}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    }
  })();
  window.__biggyOlympusPttClient = () => PTT_CLIENT_ID;
  const DIAG_FLAG_KEY = `hermes-gui-debug:${GUI_ID}`;
  try {
    Object.defineProperty(window, '__HERMES_GUI_ID__', {
      value: GUI_ID,
      writable: false,
      configurable: false,
    });
  } catch (_) {
    window.__HERMES_GUI_ID__ = GUI_ID;
  }
  try {
    Object.defineProperty(window, '__HERMES_PROFILE_ID__', {
      value: PROFILE_ID,
      writable: false,
      configurable: false,
    });
  } catch (_) {
    window.__HERMES_PROFILE_ID__ = PROFILE_ID;
  }
  window.__BIGGY_BUILD_ID__ = BUILD_ID;

  const state = {
    profile: PROFILE_ID,
    model: '',
    provider: '',
    providerLabel: '',
    ready: false,
    sessionId: '',
  };
  let identityTimer = null;
  let diagTimer = null;
  let ragWorldTimer = null;
  let ragIngestPollTimer = null;
  let ragIngestStatusInFlight = false;
  let conversationLaneTimer = null;
  let conversationLaneRenderQueued = false;
  let activeSessionReconcileTimer = null;
  let activeSessionReconcileInFlight = false;
  let activeSessionReconcileTickConsumed = false;
  let activeSessionReconcileSignature = '';
  let completionMessages = [];
  let completionMessagesSessionId = '';
  let apiVoiceDraft = null;
  let liveTurnPhase = '';
  let pttProcessingTurnFloor = 0;

  function createLiveTurnBoundary() {
    let serial = 0;
    let watermark = 0;
    let turnFloor = 0;
    let bound = false;
    const baseline = new Set();
    let notice = null;

    function stamp(message) {
      const value = Number(message && message.timestamp || 0);
      return Number.isFinite(value) ? value : 0;
    }

    function key(message) {
      return [
        stamp(message),
        message && message.role || '',
        String(message && message.content || '').slice(0, 120),
      ].join('|');
    }

    function begin(existing, floor = 0) {
      turnFloor = floor;
      serial += 1;
      watermark = 0;
      baseline.clear();
      bound = true;
      notice = null;
      (Array.isArray(existing) ? existing : []).forEach((message) => {
        if (!message) return;
        baseline.add(key(message));
        watermark = Math.max(watermark, stamp(message));
      });
      return serial;
    }

    function isFresh(message) {
      if (!message || !bound) return false;
      if (message._current_turn) return true;
      if (stamp(message) < turnFloor) return false;
      const value = stamp(message);
      if (value > watermark) return true;
      if (value === watermark && value > 0 && !baseline.has(key(message))) return true;
      return false;
    }

    function accept(messages, epoch) {
      if (!bound || epoch !== serial) return { stale: true, messages: [] };
      return {
        stale: false,
        messages: (Array.isArray(messages) ? messages : []).filter(isFresh),
      };
    }

    function fail(transcript, errorText) {
      if (!bound) return null;
      notice = {
        transcript: String(transcript || '').trim(),
        error: String(errorText || 'This request did not complete.').trim(),
      };
      return notice;
    }

    function visible(messages) {
      if (!bound) return [];
      const fresh = (Array.isArray(messages) ? messages : []).filter(isFresh);
      if (fresh.length || !notice) return fresh;
      const rows = [];
      if (notice.transcript) {
        rows.push({ role: 'user', content: notice.transcript, _current_turn: true });
      }
      rows.push({
        role: 'assistant',
        content: notice.error,
        assistant_identity: 'biggy',
        _current_turn: true,
      });
      return rows;
    }

    return {
      begin,
      accept,
      fail,
      visible,
      serial: () => serial,
      bound: () => bound,
    };
  }

  const liveTurn = createLiveTurnBoundary();

  function existingLiveTranscript() {
    const rows = [];
    if (Array.isArray(completionMessages)) rows.push(...completionMessages);
    try {
      if (typeof S !== 'undefined' && S && Array.isArray(S.messages)) rows.push(...S.messages);
    } catch (_) {}
    return rows;
  }

  function coordinatedPhysicalPair(rows) {
    if (!Array.isArray(rows)) return null;
    const user = rows.findLast(row => row?.role === 'user');
    const answer = rows.findLast(row => row?.role === 'assistant');
    const input = user?.biggy_realtime, output = answer?.biggy_realtime;
    if (input?.transport !== 'physical_pedal' || output?.transport !== 'physical_pedal'
        || !/^v_[a-f0-9]{28}$/.test(input.turn_id || '') || !/^h_[a-f0-9]{28}$/.test(input.request_id || '')
        || !/^press_[a-f0-9]{32}$/.test(input.physical_press_id || '') || !/^[a-f0-9]{32}$/.test(input.selection_epoch || '')
        || !['turn_id', 'request_id', 'physical_press_id', 'selection_epoch'].every(key => input[key] === output[key])) return null;
    return {user, answer, input, output};
  }

  function currentPhysicalPresentation(sid) {
    return completionMessagesSessionId === sid ? coordinatedPhysicalPair(completionMessages) : null;
  }

  function regressesPhysicalPresentation(sid, messages) {
    const visible = currentPhysicalPresentation(sid);
    if (!visible) return false;
    const user = messages.findLast(row => row?.role === 'user');
    if (!user || Number(user.timestamp || 0) < Number(visible.user.timestamp || 0)) return true;
    if (user.biggy_realtime?.turn_id !== visible.input.turn_id) return false;
    const incoming = coordinatedPhysicalPair(messages);
    if (!incoming || incoming.input.request_id !== visible.input.request_id
        || incoming.input.physical_press_id !== visible.input.physical_press_id
        || incoming.input.selection_epoch !== visible.input.selection_epoch) return true;
    return incoming.output.state === 'pending' && (visible.output.state !== 'pending'
        || (Boolean(visible.answer.content || visible.answer.spoken_text) && !incoming.answer.content && !incoming.answer.spoken_text));
  }

  function bindLiveTurnFromStatus(status) {
    if (!status || typeof status !== 'object') return;
    // Legacy pedal status cannot replace an OpenCode conversation's outcome.
    if (typeof S !== 'undefined' && S.session?.agent_runtime === 'opencode') return;
    const phase = String(status.phase || '').toLowerCase();
    const instance = String(status.ptt_instance || '');
    if (instance && instance !== 'biggy') return;
    if (phase === 'processing' && liveTurnPhase !== 'processing') {
      pttProcessingTurnFloor = Date.now() / 1000 - 2;
      // Managed ACK can move speaking back to processing for the same press.
      // A generic sidecar phase cannot replace the exact coordinated pair.
      if (!currentPhysicalPresentation(currentHermesSessionId())) {
        liveTurn.begin(existingLiveTranscript(), pttProcessingTurnFloor);
        completionMessages = [];
        const lane = document.getElementById('biggyArgusConversationLane');
        if (lane) delete lane.dataset.signature;
        renderArgusConversationLane();
      }
    } else if (liveTurnPhase === 'processing' && phase !== 'processing') {
      pttProcessingTurnFloor = 0;
    }
    if (phase === 'error' && liveTurnPhase && liveTurnPhase !== 'error') {
      if (!liveTurn.bound()) {
        liveTurn.begin(existingLiveTranscript());
        completionMessages = [];
      }
      liveTurn.fail(
        status.turn_transcript,
        status.turn_error || 'This request did not complete.',
      );
      const lane = document.getElementById('biggyArgusConversationLane');
      if (lane) delete lane.dataset.signature;
      renderArgusConversationLane();
    }
    liveTurnPhase = phase;
  }
  let ragTraceObserverInstalled = false;
  let ragTraceStatusListenerInstalled = false;
  let ragWorldReady = false;
  let pendingRagTrace = null;
  let started = false;
  let pttInstalled = false;
  let sessionEnsurePromise = null;
  let sharedCenterlineLayoutObserver = null;

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  }

  function el(tag, className, html) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (html !== undefined) node.innerHTML = html;
    return node;
  }

  function providerLabel(id) {
    const raw = String(id || '').trim();
    if (!raw) return '';
    const key = raw.toLowerCase();
    if (key === 'lmstudio' || key === 'lm-studio' || key === 'lm_studio') return 'LM Studio';
    if (key === 'openai') return 'OpenAI';
    if (key === 'anthropic') return 'Anthropic';
    if (key === 'custom' || key.startsWith('custom:')) return 'Custom';
    return raw;
  }

  function brandVisibleText(value) {
    if (typeof value !== 'string' || !value) return value;
    // Shared static defaults say "Smedley Voice"; Biggy must rewrite voice chrome only.
    // Do NOT globally rewrite the word Smedley (host/RAG references stay valid).
    let next = value
      .replace(/Smedley Voice/g, 'Biggy Voice')
      .replace(/Exit Smedley Voice/g, 'Exit Biggy Voice')
      .replace(/Connecting Smedley Voice/g, 'Connecting Biggy Voice')
      .replace(/Disconnect Smedley Voice/g, 'Disconnect Biggy Voice')
      .replace(/Stop Smedley Voice/g, 'Stop Biggy Voice')
      .replace(/Smedley Voice ·/g, 'Biggy Voice ·')
      .replace(/GPT Voice/g, 'Biggy Voice');
    if (/hermes/i.test(next)) {
      next = next
        .replace(/\bHERMES\b/g, 'BIGGY')
        .replace(/\bHermes\b/g, 'Biggy')
        .replace(/\bhermes\b/g, 'biggy');
    }
    return next;
  }

  function rewriteGptVoiceInLocales() {
    try {
      if (typeof LOCALES !== 'object' || !LOCALES) return;
      Object.keys(LOCALES).forEach((lang) => {
        const bag = LOCALES[lang];
        if (!bag || typeof bag !== 'object') return;
        Object.keys(bag).forEach((key) => {
          const val = bag[key];
          if (typeof val !== 'string' || !/(GPT Voice|Smedley Voice)/i.test(val)) return;
          bag[key] = brandVisibleText(val);
        });
      });
    } catch (_) {}
    try {
      if (typeof applyLocaleToDOM === 'function') applyLocaleToDOM();
    } catch (_) {}
  }

  function rewriteGptVoiceInDom(root) {
    const scope = root || document;
    const ATTRS = ['data-tooltip', 'title', 'aria-label', 'placeholder', 'alt'];
    const nodes = scope.querySelectorAll
      ? scope.querySelectorAll('#btnGptVoice, #gptVoiceLabel, #gptVoiceBar, #btnGptVoiceStop, #btnGptVoiceTalk, [data-i18n*="gpt_voice"], [data-i18n-title*="gpt_voice"], [data-tooltip*="GPT Voice"], [aria-label*="GPT Voice"], [data-tooltip*="Smedley Voice"], [aria-label*="Smedley Voice"]')
      : [];
    nodes.forEach((node) => {
      ATTRS.forEach((attr) => {
        if (!node.hasAttribute || !node.hasAttribute(attr)) return;
        const cur = node.getAttribute(attr);
        const next = brandVisibleText(cur);
        if (next !== cur) node.setAttribute(attr, next);
      });
      if (node.childNodes && node.childNodes.length === 1 && node.firstChild.nodeType === Node.TEXT_NODE) {
        const cur = node.textContent;
        const next = brandVisibleText(cur);
        if (next !== cur) node.textContent = next;
      }
    });
    // Catch settings copy and any leftover text nodes under voice chrome.
    [
      'gptVoiceLabel',
      'btnGptVoice',
      'btnGptVoiceStop',
      'settings_label_gpt_realtime_voice',
    ].forEach((id) => {
      const node = document.getElementById(id);
      if (!node || typeof node.textContent !== 'string') return;
      const next = brandVisibleText(node.textContent);
      if (next !== node.textContent) node.textContent = next;
    });
    document.querySelectorAll('[data-i18n="settings_label_gpt_realtime_voice"], [data-i18n="settings_desc_gpt_realtime_voice"]').forEach((node) => {
      const next = brandVisibleText(node.textContent || '');
      if (next && next !== node.textContent) node.textContent = next;
    });
    const settingLabel = document.querySelector('[data-i18n="settings_label_gpt_realtime_voice"]');
    const settingDescription = document.querySelector('[data-i18n="settings_desc_gpt_realtime_voice"]');
    if (settingLabel) settingLabel.textContent = 'Biggy Voice (native planner)';
    if (settingDescription) {
      settingDescription.textContent = 'Show the dictation-based Biggy Voice control when API Voice is explicitly disabled. Browser or configured server transcription feeds the configured native planner; final output keeps the existing Smedley room/headset route. No OpenAI Realtime session is opened by this mode.';
    }
  }

  function installBiggyVoiceLabels() {
    rewriteGptVoiceInLocales();
    rewriteGptVoiceInDom(document);
    if (window.__biggyVoiceLabelTimer) return;
    // realtime_voice.js rewrites labels on state changes; keep Biggy naming sticky.
    window.__biggyVoiceLabelTimer = setInterval(() => {
      rewriteGptVoiceInDom(document);
    }, 1500);
  }

  const biggyV6VoiceState = {
    active: false,
    talking: false,
    processing: false,
  };

  function setBiggyV6VoicePhase(phase, detail) {
    const bar = document.getElementById('gptVoiceBar');
    const label = document.getElementById('gptVoiceLabel');
    const button = document.getElementById('btnGptVoice');
    const talk = document.getElementById('btnGptVoiceTalk');
    const stop = document.getElementById('btnGptVoiceStop');
    const guard = document.getElementById('gptVoiceGuard');
    const normalized = String(phase || 'listening').toLowerCase();
    if (bar) {
      bar.style.display = biggyV6VoiceState.active ? 'flex' : 'none';
      bar.dataset.phase = normalized;
    }
    if (label) {
      const suffix = detail ? ` · ${detail}` : '';
      label.textContent = `Biggy Voice · ${normalized.toUpperCase()}${suffix}`;
    }
    if (button) button.setAttribute('aria-pressed', biggyV6VoiceState.active ? 'true' : 'false');
    if (talk) {
      talk.disabled = !biggyV6VoiceState.active || biggyV6VoiceState.processing;
      talk.textContent = biggyV6VoiceState.talking ? 'Listening…' : 'Hold to talk';
      talk.setAttribute('aria-label', biggyV6VoiceState.talking ? 'Listening' : 'Hold to talk');
    }
    if (stop) {
      stop.textContent = 'End';
      stop.setAttribute('aria-label', 'End Biggy Voice');
    }
    if (guard) guard.style.display = 'none';
  }

  function localBiggyVoiceReady(){
    if(window.__biggyVoiceConfiguredMode==='local')return true;
    setBiggyV6VoicePhase('error',window.__biggyVoiceConfiguredMode==='api'?'API Voice is preparing; no microphone was opened.':'Voice mode is not verified yet; no microphone was opened.');
    return false;
  }
  let localVoiceClient=null, localDocumentPresentationOwner=null;
  function localVoiceContext(){
    const session=typeof S!=='undefined'?S.session:null;
    return {sid:String(session?.session_id||''),profile:String(S.activeProfile||session?.profile||'').toLowerCase(),runtime:session?.agent_runtime||document.getElementById('biggyConversationRuntime')?.value||'',writable:!session?.read_only&&!S.busy&&!session?.active_stream_id&&!session?.is_streaming,generation:window.__biggyPromptSelectionSerial?.(),draft:document.getElementById('msg')?.value||'',files:[...(S.pendingFiles||[])],workspace:session?.workspace||''};
  }
  function getLocalVoiceClient(){
    if(localVoiceClient)return localVoiceClient;
    if(!window.BiggyLocalVoice||!window.BiggyInputCapture)throw Error('Local Voice is preparing. No microphone was opened.');
    const clientId=window.BiggyInputCapture.env.clientId,key='biggy:local-voice:request:v1:'+clientId;
    localVoiceClient=new window.BiggyLocalVoice({clientId,context:localVoiceContext,mode:()=>window.__biggyVoiceConfiguredMode,captureAvailable:()=>!!window.BiggyCapture&&!window.BiggyCapture.busy(),newSession:options=>window.newSession(false,options),uuid:()=>{const rid=crypto.randomUUID();localDocumentPresentationOwner=window.__biggyCaptureDocumentCompletion?.(localVoiceContext().sid,rid)||null;return rid;},review:()=>window.__argusPAReviewContext?.()||null,
      read:()=>{const raw=localStorage.getItem(key);if(!raw)return null;const record=JSON.parse(raw);if(record.version!==1||record.client_id!==clientId||typeof record.request_id!=='string')throw Error('The retained local Voice receipt is unreadable; nothing was resent.');return record;},write:record=>localStorage.setItem(key,JSON.stringify(record)),
      digest:async text=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),byte=>byte.toString(16).padStart(2,'0')).join(''),
      api:(op,body)=>op==='status'?window.api('/api/biggy/local-voice/status?'+new URLSearchParams({session_id:body.session_id,request_id:body.request_id,client_id:clientId}),{retries:0}):window.api(op==='prepare'?'/api/opencode/start-reservation':'/api/chat',{method:'POST',retries:0,timeoutMs:185000,timeoutToast:false,body:JSON.stringify(body)}),
      cancel:record=>window.api('/api/opencode/start-cancel',{method:'POST',retries:0,body:JSON.stringify({session_id:record.session_id,request_id:record.request_id})}),
      phase:setBiggyV6VoicePhase,clearDraft:snapshot=>{const box=document.getElementById('msg');if(!box||box.value!==snapshot.draft||!localVoiceContext().sid||!localVoiceClient.match(snapshot,localVoiceContext(),true))return;window._clearComposerDraft?.(snapshot.sid,snapshot.draft,[]);box.value='';window.autoResize?.();},
      reload:async sid=>{const owner=localDocumentPresentationOwner;await window.loadSession?.(sid,{force:true,externalRefreshReason:'biggy-local-voice-result'});if(owner?.sid===sid)await window.__biggyCompleteDocumentPresentation?.(owner);},output:async(sid,selector,isCurrent)=>{
        if(routeOutputMuted()){setBiggyV6VoicePhase('listening','Final result displayed; output is muted.');return;}
        if(!window.BiggyRetainedOutput||!window.BiggyOutputRenderer?.sidecar)throw Error('Retained output is not ready. The result remains in this conversation.');
        const state=await window.BiggyRetainedOutput.play({session_id:sid,selector,purpose:'local_voice_final',engine:'sidecar',isCurrent:()=>biggyV6VoiceState.active&&isCurrent(),render:(segment,ctx)=>window.BiggyOutputRenderer.sidecar(segment,ctx,{purpose:'local_voice_final'})});
        if(state!=='completed')throw Error('Final playback is unconfirmed. Its original receipt was retained; nothing was replayed.');
      }
    });return localVoiceClient;
  }
  async function submitBiggyV6Voice(transcript){
    if(!localBiggyVoiceReady())return;
    window.__biggyV6VoicePending=false;window._micPendingSend=false;biggyV6VoiceState.talking=false;
    biggyV6VoiceState.processing=true;setBiggyV6VoicePhase('thinking','Configured native planner · visible acknowledgment');
    try{const result=await getLocalVoiceClient().submit(transcript);if(result?.state==='context_changed')throw Error('The result belongs to its original conversation. No new draft or conversation was changed.');setBiggyV6VoicePhase('listening');}
    catch(error){setBiggyV6VoicePhase('error',String(error.message||error));window.showToast?.(String(error.message||error),7000,'error');}
    finally{biggyV6VoiceState.processing=false;}
  }

  function installBiggyV6VoiceController() {
    if (window.__biggyV6VoiceController) return;
    const controller = {
      isActive: () => biggyV6VoiceState.active,
      isTalking: () => biggyV6VoiceState.talking,
      start() {
        if(!localBiggyVoiceReady())return;
        biggyV6VoiceState.active = true;
        biggyV6VoiceState.talking = false;
        biggyV6VoiceState.processing = false;
        setBiggyV6VoicePhase('listening', 'Browser/server dictation · configured native planner');
        try{const client=getLocalVoiceClient(),record=client.env.read();if(record&&record.phase!=='completed')void client.inspect().then(()=>setBiggyV6VoicePhase('listening','Original request settled; inspect its conversation. Your draft was preserved.')).catch(error=>setBiggyV6VoicePhase('error',error.message));}catch(error){setBiggyV6VoicePhase('error',error.message);}
      },
      stop(event) {
        localVoiceClient?.cancel();void window.__biggyStopRetainedOutput?.(event).catch(error=>window.showToast?.(error.message,6000,'error'));
        if (biggyV6VoiceState.talking && typeof window._stopMic === 'function') {
          try { window._stopMic(); } catch (_) {}
        }
        window.__biggyV6VoicePending = false;
        window._micPendingSend = false;
        biggyV6VoiceState.paSpeechTicket=(biggyV6VoiceState.paSpeechTicket||0)+1;
        biggyV6VoiceState.active = false;
        biggyV6VoiceState.talking = false;
        biggyV6VoiceState.processing = false;
        setBiggyV6VoicePhase('idle');
      },
      toggle() {
        if (biggyV6VoiceState.active) this.stop();
        else this.start();
      },
      async beginTalk(event) {
        if(!localBiggyVoiceReady())return;
        if(!biggyV6VoiceState.active||biggyV6VoiceState.processing||biggyV6VoiceState.talking)return;
        biggyV6VoiceState.talking=true;setBiggyV6VoicePhase('preparing','No microphone is open yet');
        try{
          const client=getLocalVoiceClient(),ticket=await client.prepare(event);
          if(!biggyV6VoiceState.active||!biggyV6VoiceState.talking||!client.owns(ticket,true))return;
          const mic=document.getElementById('btnMic');if(!mic||mic.disabled)throw Error('Microphone is unavailable.');
          window.__biggyV6VoicePending=true;window._micPendingSend=true;setBiggyV6VoicePhase('listening');mic.click();
        }catch(error){biggyV6VoiceState.talking=false;localVoiceClient?.cancel();setBiggyV6VoicePhase('error',error.message);window.showToast?.(error.message,6000,'error');}
      },
      endTalk() {
        if (!biggyV6VoiceState.talking) return;
        if(localVoiceClient?.preparing){localVoiceClient.cancel();biggyV6VoiceState.talking=false;setBiggyV6VoicePhase('listening','Preparation canceled; no microphone was opened.');return;}
        biggyV6VoiceState.talking = false;
        setBiggyV6VoicePhase('transcribing');
        if (typeof window._stopMic === 'function') window._stopMic();
      },
      stopResponse(event) {
        this.stop(event);
      },
    };
    window.__biggyV6VoiceSubmit = submitBiggyV6Voice;
    window.__biggyV6VoiceController = controller;
    document.body.dataset.biggyVoicePath = 'native-planner-dictation';
  }

  function smedleyWebUiUrl() {
    try {
      const url = new URL(window.location.href);
      url.port = '8787';
      url.pathname = '/';
      url.search = '';
      url.hash = '';
      return url.toString();
    } catch (_) {
      return 'http://127.0.0.1:8787/';
    }
  }

  function openSmedleyGui() {
    const target = smedleyWebUiUrl();
    window.open(target, 'smedley-webui', 'noopener,noreferrer');
  }

  function isPhoneOrTabletClient() {
    try {
      const ua = String(navigator.userAgent || '');
      if (/iPhone|iPod|Android.+Mobile|Windows Phone|Mobile.+Safari/i.test(ua)) return true;
      if (/iPad|Android(?!.+Mobile)|Tablet|Kindle|Silk/i.test(ua)) return true;
      // iPadOS 13+ reports as Mac; treat touch Macs with coarse pointer as tablets.
      if (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1) return true;
      if (window.matchMedia && window.matchMedia('(pointer: coarse)').matches && window.matchMedia('(max-width: 1100px)').matches) {
        return true;
      }
    } catch (_) {}
    return false;
  }

  function stripGlassLabelsForSpeech(text) {
    let clean = String(text || '');
    // Glass / board chrome — never voice pills, lane names, or card title prefixes.
    const labelRes = [
      /\bOwner\s*ACK\b\s*:?/gi,
      /\bOwnerACK\b\s*:?/gi,
      /\bOPEN BIGGY TO DISPOSE\b/gi,
      /\bOpen Biggy to (?:APPROVE|REJECT|DISPOSE)\b/gi,
      /\b(?:please\s+)?(?:APPROVE|REJECT)\b(?=\s*[.!?,]|$)/gi,
      /\bCLOSE\s*\/\s*ACK\b/gi,
      /\bCLOSE STALE\b/gi,
      /\bCANCEL SCHEDULED\b/gi,
      /\b(?:BIGGY|HERMES|CURSOR|CLAUDE|GPT|VAL|FLEET)\s+(?:pill|lane|card|label|badge|source)\b/gi,
      /\b(?:pill|lane|card|label|badge)\s+(?:BIGGY|HERMES|CURSOR|CLAUDE|GPT|VAL|FLEET)\b/gi,
      /\bsource[_ ](?:pill|system|host)\b/gi,
      /\b(?:on|in|the)\s+Attention\b/gi,
      /\bAttention\s+(?:pane|column|lane)\b/gi,
      /\b(?:Scheduled|Archived|Complete)\s+(?:pane|column|lane|card)\b/gi,
      /\bACK-[A-Za-z0-9._-]+\b/g,
      /\bt_[0-9a-f]{8}\b/gi,
      /(?:^|[\s"'(])(?:OwnerACK|Cursor(?:\/[A-Za-z0-9._-]+)?|Hermes(?:\/[A-Za-z0-9._-]+)?|Claude)\s*[:\/—-]+\s*/gi,
    ];
    for (let i = 0; i < 3; i += 1) {
      for (const re of labelRes) clean = clean.replace(re, ' ');
    }
    clean = clean.replace(/(?:^|[\s,;:])(?:BIGGY|HERMES|CURSOR|CLAUDE|GPT|VAL|FLEET|UNKNOWN)(?=\s|[.,!?;:]|$)\s*/g, ' ');
    for (let i = 0; i < 4; i += 1) {
      const next = clean.replace(/\b(?:with|a|an|the|says?|needs?|for|to|on|in|of|and|or)\s*[.!?]*\s*$/i, '').trim();
      if (next === clean.trim()) break;
      clean = next;
    }
    return clean.replace(/\s+/g, ' ').replace(/\s+([.!?])/g, '$1').trim();
  }

  function stripForSmedleySpeak(raw) {
    let clean = String(raw || '');
    if (typeof window._stripForTTS === 'function') {
      try { clean = String(window._stripForTTS(clean) || ''); } catch (_) {}
    } else {
      // Fallback mirrors ui.js voice-safe document sanitizer when TTS helper
      // is unavailable (load order / non-chat surfaces): answer prose only.
      clean = clean
        .replace(/(^|\n)[ \t]*Document links(?:\s+for\s+[“"][^”"]*[”"])?(?:\s*\(sidecar preview\))?\s*:?[ \t]*(?=\n|$)/gi, '$1')
        .replace(/\bDocument links(?:\s+for\s+[“"][^”"]*[”"])?(?:\s*\(sidecar preview\))?\s*:?/gi, ' ')
        .replace(/\(\s*score\s*=\s*[-+]?\d*\.?\d+\s*\)/gi, ' ')
        .replace(/\b(?:sidecar preview|lan_url|card title|source pill|owner\s*ack)\b\s*:?/gi, ' ');
      for (let i = 0; i < 8; i += 1) {
        const next = clean.replace(/\{[^{}]*\}/g, (body) => (
          /"(?:matches|collection|lan_url|snippet|source|score|url|markdown)"\s*:/i.test(body) ? ' ' : body
        ));
        if (next === clean) break;
        clean = next;
      }
      clean = clean
        .replace(/\b(?:matches|collection|snippet|source|topk|library_only|snippet_chars)\b\s*[:=]\s*/gi, ' ');
      if (/"matches"\s*:/i.test(clean) || /\b(?:matches|collection)\b\s*[:=]/i.test(clean)) {
        clean = '';
      } else {
        clean = clean
          .replace(/```[\s\S]*?```/g, ' ')
          .replace(/`([^`]*)`/g, '$1')
          .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
          .replace(/\[[^\]]*\]\([^)]*\)/g, ' ')
          .replace(/https?:\/\/[^\s<>\]\)"']+/gi, ' ')
          .replace(/\/api\/extensions\/smedley-engineering\/sidecar\/(?:preview|doc)\/[^\s<>\]\)"']*/gi, ' ')
          .replace(/\b[\w./\\-]+\.(?:pdf|docx?|xlsx?|pptx?|txt|md)\b/gi, ' ')
          .replace(/#{1,6}\s/g, '')
          .replace(/[*_~]+/g, '')
          .replace(/(^|\n)[ \t]*[-*•]\s+/g, '$1')
          .replace(/\n{2,}/g, '. ')
          .replace(/\n/g, ' ');
        clean = clean.replace(/\s+/g, ' ').replace(/\s+([,.;:!?])/g, '$1').trim();
      }
    }
    return stripGlassLabelsForSpeech(clean);
  }

  function resolveArgusVoiceId() {
    // Last A.R.G.U.S. hard-bind turn only — do not change Biggy default Austin.
    try {
      const msgs = (typeof S !== 'undefined' && Array.isArray(S.messages)) ? S.messages : [];
      for (let i = msgs.length - 1; i >= 0; i--) {
        const m = msgs[i];
        if (m && m.role === 'assistant' && (m.ask_argus_hard_bind || m.ask_jarvis_hard_bind)) {
          return String(m.tts_voice_id || 'rvugSNzdY0NcpG2PKe4B').trim();
        }
        if (m && m.role === 'assistant') break;
      }
      const rows = document.querySelectorAll('.assistant-segment[data-raw-text]');
      const last = rows.length ? rows[rows.length - 1] : null;
      const fromDom = last && last.dataset ? String(last.dataset.ttsVoiceId || '').trim() : '';
      if (fromDom) return fromDom;
    } catch (_) {}
    return '';
  }

  function splitSmedleySpeech(text, maxChars) {
    const limit = Math.max(200, Number(maxChars) || 760);
    let remaining = String(text || '').replace(/\s+/g, ' ').trim();
    const chunks = [];
    while (remaining.length > limit) {
      const windowText = remaining.slice(0, limit + 1);
      const candidates = [
        windowText.lastIndexOf('. '),
        windowText.lastIndexOf('! '),
        windowText.lastIndexOf('? '),
        windowText.lastIndexOf('; '),
        windowText.lastIndexOf(': '),
        windowText.lastIndexOf(', '),
        windowText.lastIndexOf(' '),
      ];
      let cut = Math.max.apply(null, candidates);
      // Prefer a natural boundary, but never let one long sentence exceed the
      // speech service's 800-character contract.
      if (cut < Math.floor(limit * .55)) cut = limit;
      else cut += 1;
      const chunk = remaining.slice(0, cut).trim();
      if (chunk) chunks.push(chunk);
      remaining = remaining.slice(cut).trim();
    }
    if (remaining) chunks.push(remaining);
    return chunks;
  }

  let smedleySpeechTail = Promise.resolve();

  window.__biggyLegacySidecarVoiceId=()=>resolveArgusVoiceId();
  async function speakOnSmedley(text, opts) {
    opts = opts || {};
    const clean = stripForSmedleySpeak(text);
    if (!clean) return false;
    let voiceId = opts.voice_id ? String(opts.voice_id).trim() : '';
    // Exact override: speechSynthesis sink and other no-opts callers were
    // posting /speak with no voice_id → Austin. Ask Argus turns must carry
    // Alistar through this single Smedley-sink choke point.
    // Review speech carries its server-selected voice. Never silently fall back
    // to Austin if that identity is missing or malformed.
    if (opts.personality === 'smedley' && !/^[A-Za-z0-9_-]{8,64}$/.test(voiceId)) return false;
    if (!voiceId) voiceId = resolveArgusVoiceId();
    if (!/^[A-Za-z0-9_-]{8,64}$/.test(voiceId)) voiceId = '';
    const chunks = splitSmedleySpeech(clean, 760);
    const dispatch = async () => {
      try {
        for (const chunk of chunks) {
          if (opts.canSpeak && !opts.canSpeak()) return false;
          const body = { text: chunk, wait: true };
          if (voiceId) body.voice_id = voiceId;
          if (opts.personality === 'smedley') body.assistant_identity = 'smedley';
          // wait=true makes each chunk finish playback before the next begins;
          // this prevents both the former 800-character cutoff and overlap.
          await proxyJson('/speak', {
            method: 'POST',
            timeoutMs: 190000, timeoutToast: false, retries: 0,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          });
        }
        return true;
      } catch (_) {
        return false;
      }
    };
    const queued = smedleySpeechTail.catch(() => false).then(dispatch);
    smedleySpeechTail = queued;
    return queued;
  }

  function isGreetingPrompt(text) {
    return /^\s*good\s+(morning|afternoon)\s*,?\s*biggy\b/i.test(String(text || '').trim());
  }

  function installGreetingAck() {
    if (window.__biggyGreetingAckPatched) return;
    window.__biggyGreetingAckPatched = true;
    const fire = (raw) => {
      try {
        if (document.getElementById('biggyTextOnlyNextSend')?.checked) return;
        if (!isGreetingPrompt(raw)) return;
        // A typed greeting has no audio owner yet. Keep this fixed acknowledgment
        // visible-only; actual final speech uses its governed retained source.
        window.showToast?.('Just a sec, Rick...',1500);
      } catch (_) {}
    };
    // Capture send from common Hermes/Biggy composers.
    document.addEventListener('keydown', (ev) => {
      try {
        if (ev.key !== 'Enter' || ev.shiftKey) return;
        const t = ev.target;
        if (!t) return;
        const tag = (t.tagName || '').toLowerCase();
        if (tag !== 'textarea' && tag !== 'input' && !t.isContentEditable) return;
        const val = t.isContentEditable ? (t.textContent || '') : (t.value || '');
        fire(val);
      } catch (_) {}
    }, true);
    document.addEventListener('click', (ev) => {
      try {
        const btn = ev.target && ev.target.closest
          ? ev.target.closest('button[type="submit"], button.send, .send-button, [data-testid="send"], #send-button')
          : null;
        if (!btn) return;
        const box = document.querySelector('textarea, [contenteditable="true"], .composer textarea, #prompt');
        if (!box) return;
        const val = box.isContentEditable ? (box.textContent || '') : (box.value || '');
        fire(val);
      } catch (_) {}
    }, true);
  }

  function installSmedleyAudioPolicy() {
    const mobile = isPhoneOrTabletClient();
    window.__biggyAudioSink = mobile ? 'local' : 'smedley';
    document.body.dataset.biggyAudioSink = window.__biggyAudioSink;

    // Desktop/remote GUIs: never play Biggy on the viewing machine.
    // Spoken output is Smedley room (soundbar/speakers) or headset via pedal TTS.
    // Tablets retain their local voice controls, but still install the Argus
    // guard below so browser auto-read cannot replace Alistar with Austin.
    if (!mobile) try {
      if (window.speechSynthesis && !window.__biggySpeechSynthPatched) {
        const synth = window.speechSynthesis;
        const origSpeak = synth.speak.bind(synth);
        synth.speak = function biggySinkSpeak(utter) {
          const profile=String(typeof S!=='undefined'?(S.activeProfile||S.session?.profile||''):'').toLowerCase();
          if(profile!=='biggy')return origSpeak(utter);
          // Retained browser-engine replies use the managed sidecar renderer.
          // A synthetic onend would claim delivery before actual hardware completion.
          if(utter&&typeof utter.onerror==='function')utter.onerror({error:'not-allowed',message:'Use retained reply output permission.'});
          window.showToast?.('Select a retained reply for governed room/headset playback.',5000,'error');
        };
        window.__biggySpeechSynthPatched = true;
        window.__biggySpeechSynthOrigSpeak = origSpeak;
      }
    } catch (_) {}

    // Keep the Biggy Voice button visible. Desktop browser TTS / auto-read
    // still sinks to Smedley room/headset via /speak; WebRTC Biggy Voice remains
    // available for hold-to-talk when the operator wants it.

    // Route hands-free / auto-read assistant replies to Smedley speakers.
    // Retry until autoRead exists — first shell paint can outrun ui.js define.
    const installAutoReadSink = function () {
      if (typeof window.autoReadLastAssistant !== 'function') return false;
      if (window.__biggyAutoReadArgusVoice === true) return true;
      const prior = window.autoReadLastAssistant;
      window.autoReadLastAssistant = function biggyAutoReadToSmedley() {
        if(window.__biggyBootHydrationPhase)return;
        // The native bridge qualifies the exact retained row and preserves its
        // configured renderer/route; this wrapper never emits caller prose.
        return prior.apply(this,arguments);
      };
      window.__biggyAutoReadArgusVoice = true;
      window.__biggyAutoReadPatched = true;
      return true;
    };
    if (!installAutoReadSink()) {
      let tries = 0;
      const timer = setInterval(function () {
        tries += 1;
        if (installAutoReadSink() || tries >= 20) clearInterval(timer);
      }, 250);
    }

    const note = document.getElementById('biggyHeaderNote');
    if (!mobile && note && !note.textContent) {
      note.textContent = 'Audio → Smedley room/headset';
      setTimeout(() => {
        if (note.textContent === 'Audio → Smedley room/headset') note.textContent = '';
      }, 5000);
    }
  }

  function isBiggyInstance() {
    if (state.ready && state.profile === 'biggy') return true;
    try {
      if (typeof S !== 'undefined' && S && String(S.activeProfile || '').toLowerCase() === 'biggy') {
        return true;
      }
    } catch (_) {}
    return state.profile === 'biggy';
  }

  function installDocumentTitle() {
    document.title = DOC_TITLE;
    const apple = document.querySelector('meta[name="apple-mobile-web-app-title"]');
    if (apple) apple.setAttribute('content', BRAND);
  }

  function installComposerBranding() {
    const composer = document.getElementById('msg');
    if (!composer) return;
    if (composer.getAttribute('placeholder') !== PLACEHOLDER) {
      composer.setAttribute('placeholder', PLACEHOLDER);
    }
  }

  function installPromptInlineControls() {
    const box = document.getElementById('composerBox');
    if (!box) return null;
    const makeHost = (id, className, label) => {
      let host = document.getElementById(id);
      if (!host) {
        host = el('div', className);
        host.id = id;
        host.setAttribute('aria-label', label);
        host.setAttribute('data-testid', id);
        box.appendChild(host);
      }
      return host;
    };
    // Keep every compact prompt control in one right-anchored group.  That
    // leaves the message field genuinely left aligned and keeps the composer
    // at its flight-deck height even while Biggy Voice expands.
    const left = makeHost('biggyPromptInlineLeft', 'biggy-prompt-inline-left', 'Prompt controls');
    const right = makeHost('biggyPromptInlineControls', 'biggy-prompt-inline-controls', 'Prompt controls');
    // Reuse the native menu and handlers, outside the hidden native footer.
    const savedPopup = document.getElementById('savedPromptsPopup');
    if (savedPopup && savedPopup.parentElement !== box) box.appendChild(savedPopup);
    const makeProxy = (sourceId, proxyId, host, label) => {
      const source = document.getElementById(sourceId);
      if (!source || host.querySelector(`#${proxyId}`)) return;
      const proxy = source.cloneNode(true);
      proxy.id = proxyId;
      proxy.removeAttribute('style');
      proxy.removeAttribute('onclick');
      for (const attribute of [...proxy.attributes]) {
        if (attribute.name.startsWith('data-i18n')) proxy.removeAttribute(attribute.name);
      }
      proxy.setAttribute('aria-label', label || source.getAttribute('aria-label') || source.title || sourceId);
      proxy.dataset.biggyNativeControl = sourceId;
      proxy.addEventListener('click', (event) => {
        event.preventDefault();
        // The native document outside-click handler knows its native button.
        // Do not let the outer proxy click immediately dismiss that same menu.
        if (sourceId === 'btnSavedPrompts') event.stopPropagation();
        const nativeControl = document.getElementById(sourceId);
        if (sourceId === 'btnVoiceMode') {
          // Preserve the native trusted-gesture admission, including its own
          // draft/context/capture checks. HTMLElement.click() loses trust.
          if (event.isTrusted === true && !proxy.hidden && nativeControl
              && !nativeControl.disabled && typeof nativeControl.onclick === 'function'
              && localStorage.getItem('hermes-voice-mode-button') === 'true'
              && nativeControl.style.display !== 'none'
              && !nativeControl.classList.contains('composer-control-hidden')) {
            nativeControl.onclick.call(nativeControl, event);
          }
          return;
        }
        if (nativeControl && !nativeControl.disabled) nativeControl.click();
      });
      host.appendChild(proxy);
      const sync = () => {
        if (sourceId === 'btnVoiceMode') {
          const ready = localStorage.getItem('hermes-voice-mode-button') === 'true'
            && typeof source.onclick === 'function' && source.style.display !== 'none'
            && !source.classList.contains('composer-control-hidden');
          proxy.classList.toggle('composer-control-hidden', source.classList.contains('composer-control-hidden'));
          proxy.hidden = !ready;
          proxy.style.display = ready ? '' : 'none';
        }
        if (sourceId === 'btnSend') {
          if (proxy.innerHTML !== source.innerHTML) proxy.innerHTML = source.innerHTML;
          const actionLabels = {stop:'Stop generation',send:'Send message',queue:'Queue message',interrupt:'Interrupt and send',steer:'Steer current response'};
          const actionLabel = actionLabels[source.dataset.action] || source.getAttribute('aria-label') || label;
          proxy.setAttribute('aria-label', actionLabel);
          proxy.title = actionLabel;
          proxy.classList.toggle('stop', source.classList.contains('stop'));
        }
        proxy.disabled = !!source.disabled;
        if (source.hasAttribute('aria-expanded')) proxy.setAttribute('aria-expanded', source.getAttribute('aria-expanded'));
        const pressed = source.getAttribute('aria-pressed') === 'true'
          || (sourceId === 'btnVoiceMode' && source.classList.contains('active'));
        proxy.setAttribute('aria-pressed', pressed ? 'true' : 'false');
        proxy.classList.toggle('is-active', pressed);
      };
      sync();
      new MutationObserver(sync).observe(source, { attributes: true, childList: true, subtree: true, attributeFilter: ['disabled', 'aria-pressed', 'aria-expanded', 'aria-label', 'title', 'data-action', 'class', 'style'] });
    };
    makeProxy('btnAttach', 'biggyPromptAttachProxy', right, 'Attach files');
    makeProxy('btnSavedPrompts', 'biggyPromptSavedPromptsProxy', right, 'Saved prompts');
    makeProxy('btnMic', 'biggyPromptDictateProxy', right, 'Dictate');
    makeProxy('btnVoiceMode', 'biggyPromptHandsfreeProxy', right, 'Hands-free');
    makeProxy('btnGptVoice', 'biggyPromptVoiceProxy', right, 'Biggy Voice');
    makeProxy('btnSend', 'biggyPromptSendProxy', right, 'Send message');
    if (!document.getElementById('biggyTextOnlyNextSend')) {
      const label = document.createElement('label');
      const check = document.createElement('input');
      check.type = 'checkbox'; check.id = 'biggyTextOnlyNextSend';
      check.setAttribute('aria-label', 'Text only for next document question');
      label.append(check, document.createTextNode('Text only'));
      label.title = 'Next explicit Library document question only. Other questions are not sent while selected.';
      right.appendChild(label);
      const prompt = document.getElementById('msg');
      const update = () => {
        // This option belongs to the narrow named-document question path.
        // Server admission remains authoritative; hide and clear on any other
        // prompt so ordinary composer work never inherits a stale choice.
        const text = prompt?.value || '';
        const locationText = text.replace(/^\s*(?:ask\s+(?:argus|jarvis)\s*(?::|to\b)|have\s+(?:argus|jarvis)(?:\s+to)?\b)\s*/i, '');
        const namedLocation = /^\s*(?:please\s+)?(?:open|show|find|locate|display|pull)\b/i.test(locationText)
          && /\.pdf\b/i.test(locationText)
          && !/\b(?:how|why|should|must|connect|wire|calculate|compatible|compatibility|pairing|clearance|diameter|explain|interpret)\b/i.test(locationText);
        const eligible = namedLocation || /^\s*(?:according\s+to|from|in)\s+["“]?[^\n?]+?\.(?:pdf|docx?)["”]?\s*[,;:]?\s+(?:what|which|where|when|why|how|is|are|does|do|can)\b.+/i.test(text);
        label.hidden = !eligible;
        if (!eligible) check.checked = false;
      };
      prompt?.addEventListener('input', update);
      update();
    }
    return { left, right };
  }

  const FLEET_STATUS_PATH = '/api/biggy/fleet/status';
  let fleetLastPayload = null;
  let fleetLastReceipt = null;
  const fleetCacheKey = "biggy.fleet.rail-metadata.v1";
  let fleetVisibilityHandlerInstalled = false;
  const PRISM_OFFICE_ORIGIN = 'https://smedley.tail061f03.ts.net:5280';
  const PRISM_OFFICE_PATH = '/office.html';
  const PRISM_DESKTOP_HOSTS = Object.freeze(['machine-td', 'machine-hal', 'machine-prometheus', 'machine-hephaestus']);
  let fleetStatusTimer = 0;
  let biggyFleetDesktopPanel = null;
  let biggyFleetDesktopFrame = null;
  let biggyFleetDesktopBound = false;

  function prismDesktopSessionUrl(hostId) {
    if (!PRISM_DESKTOP_HOSTS.includes(hostId)) return '';
    return `${PRISM_OFFICE_ORIGIN}${PRISM_OFFICE_PATH}?session=desktop&host=${hostId}`;
  }

  function acceptedPrismDesktopUrl(raw, expectedHost) {
    let url;
    try { url = new URL(String(raw || '')); } catch (_) { return ''; }
    if (url.protocol !== 'https:') return '';
    if (url.origin !== PRISM_OFFICE_ORIGIN) return '';
    if (url.pathname !== PRISM_OFFICE_PATH) return '';
    if (url.username || url.password) return '';
    if (url.hash) return '';
    if (url.searchParams.get('session') !== 'desktop') return '';
    const host = url.searchParams.get('host');
    if (!PRISM_DESKTOP_HOSTS.includes(host)) return '';
    if (expectedHost && host !== expectedHost) return '';
    const keys = [...url.searchParams.keys()];
    if (keys.some((key) => key !== 'session' && key !== 'host')) return '';
    if (keys.some((key) => /pass|token|secret|auth|cookie/i.test(key))) return '';
    return prismDesktopSessionUrl(host);
  }

  function positionBiggyFleetDesktop() {
    const panel = biggyFleetDesktopPanel;
    if (!panel) return;
    const rail = document.querySelector('.biggy-top-rail-group');
    const composer = document.querySelector('#mainChat .composer-wrap')
      || document.getElementById('composerBox')
      || document.querySelector('.composer-wrap');
    // Remote desktops take the whole window; the pane's own bar carries the title and Close.
    void rail; void composer;
    panel.style.top = '0px';
    panel.style.bottom = '0px';
    panel.style.left = '0px';
    panel.style.right = '0px';
    positionBiggyWorkshop();
  }

  // Returns false when VULCAN stays open (Rick kept an unsaved design): the caller must not go on (review 78).
  function closeBiggyFleetDesktop() {
    try { if (window.__vulcanClose && window.__vulcanClose() === false) return false; } catch (_err) { /* VULCAN page closes itself */ }
    try { window.__hepRobotClose?.(); } catch (_err) { /* robot pane closes itself */ }
    window.__biggyBreadboardClose?.();
    try { window.__biggyScopeClose?.(); } catch (_err) { /* oscilloscope pane closes itself */ }
    try { window.__biggySigGenClose?.(); } catch (_err) { /* signal generator pane closes itself */ }
    try { window.__biggyBenchClose?.(); } catch (_err) { /* bench controller pane closes itself */ }
    if (biggyFleetDesktopFrame) {
      try { biggyFleetDesktopFrame.src = 'about:blank'; } catch (_err) { /* ignore */ }
      biggyFleetDesktopFrame.remove();
      biggyFleetDesktopFrame = null;
    }
    document.querySelectorAll('iframe[data-fleet-desktop-frame]').forEach((node) => node.remove());
    if (biggyFleetDesktopPanel && biggyFleetDesktopPanel.parentNode) {
      biggyFleetDesktopPanel.remove();
    }
    biggyFleetDesktopPanel = null;
    document.body.classList.remove('argus-fleet-desktop-active');
  }

  function installBiggyFleetDesktopLifecycle() {
    if (biggyFleetDesktopBound) return;
    biggyFleetDesktopBound = true;
    window.addEventListener('resize', () => {
      if (biggyFleetDesktopPanel) positionBiggyFleetDesktop();
    });
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !biggyFleetDesktopPanel) return;
      event.preventDefault();
      if (closeBiggyFleetDesktop() === false) return;
    });
    window.addEventListener('pagehide', () => {
      if (closeBiggyFleetDesktop() === false) return;
    }, { once: true });
  }

  function openPrismDesktopSession(machine) {
    const hostId = String(machine?.prism_host || '');
    const src = acceptedPrismDesktopUrl(machine?.launch_url, hostId);
    if (!src) return;
    if (closeBiggyFleetDesktop() === false) return;
    const panel = document.createElement('section');
    panel.id = 'biggyFleetDesktop';
    panel.className = 'biggy-fleet-desktop';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-label', `${machine.label || 'Fleet'} desktop`);
    panel.setAttribute('data-testid', 'biggy-fleet-desktop');
    const bar = document.createElement('div');
    bar.className = 'biggy-fleet-desktop-bar';
    const title = document.createElement('b');
    title.textContent = `${machine.label || 'Fleet'} desktop`;
    const exit = document.createElement('button');
    exit.type = 'button';
    exit.className = 'biggy-fleet-desktop-close';
    exit.setAttribute('aria-label', 'Close desktop');
    exit.textContent = 'Close';
    exit.addEventListener('click', (event) => {
      event.preventDefault();
      if (closeBiggyFleetDesktop() === false) return;
    });
    bar.append(title, exit);
    const frame = document.createElement('iframe');
    frame.title = `${machine.label || 'Fleet'} desktop`;
    frame.setAttribute('data-fleet-desktop-frame', '1');
    frame.setAttribute('referrerpolicy', 'no-referrer');
    frame.setAttribute('allow', 'clipboard-read; clipboard-write');   // Prism desktop paste (Rick 2026-12-16)
    frame.src = src;
    panel.append(bar, frame);
    document.body.append(panel);
    document.body.classList.add('argus-fleet-desktop-active');
    biggyFleetDesktopPanel = panel;
    biggyFleetDesktopFrame = frame;
    positionBiggyFleetDesktop();
    installBiggyFleetDesktopLifecycle();
    try { exit.focus(); } catch (_err) { /* ignore */ }
  }


  // Tools > LAB > JETSON / PI5: development pane with a Desktop (VNC) and a Terminal (ssh) tab, both through Prism.
  // ROSpider operator pane: one opener for the LAB button and for Biggy (window.BiggyLab).
  async function openBiggyRospider() {
    await loadBiggySharedAsset('link', '/static/hephaestus-robot.css?v=20261215demo10');
    const mod = await import('/static/hephaestus-robot.js?v=20261215demo10');
    if (window.BiggyRospider) return;
    if (closeBiggyFleetDesktop() === false) return;
    window.__hepRobotClose = () => { window.__hepRobotClose = null; mod.closeRospiderPane(); };
    mod.openRospiderPane(() => { window.__hepRobotClose = null; });
  }
  // VULCAN full page (Rick 2026-12-14 11:13). One opener for the LAB button and for Biggy (window.BiggyLab).
  async function openBiggyVulcan(trigger) {
    const tool = await import('/static/biggy-printer.js?v=20261217-forge9');
    if (document.getElementById('biggyFleetDesktop')?.classList.contains('vulcan')) return;
    if (closeBiggyFleetDesktop() === false) return;
    tool.openPrinter(trigger || null);
  }
  // Biggy's door to the Lab Equipment panes (owner 2026-12-06 09:22). The same openers the LAB buttons use.
  // 2026-12-14: JETSON left LAB (Rick 10:06); VULCAN joined.
  window.BiggyLab = {
    devices: ['pi5', 'tesla', 'vulcan', 'rospider'],
    async open(device) {
      if (device === 'rospider') return openBiggyRospider();
      if (device === 'vulcan') return openBiggyVulcan(null);
      if (device === 'pi5') return openLabDevPane('machine-pi5', 'PI5');
      if (device === 'tesla') return openLabDevPane('machine-tesla', 'TESLA');
      throw new Error('unknown lab device');
    },
    which() {
      const p = document.getElementById('biggyFleetDesktop');
      if (!p) return null;
      if (p.classList.contains('hep-robot')) return 'rospider';
      if (p.classList.contains('vulcan')) return 'vulcan';
      if (p.classList.contains('biggy-lab-dev')) { const a = p.getAttribute('aria-label') || ''; return /^PI5/.test(a) ? 'pi5' : /^TESLA/.test(a) ? 'tesla' : null; }
      return null;
    },
    close() { if (this.which()) return closeBiggyFleetDesktop() !== false; return true; },
  };
  // Biggy's door to the instrument panes (owner 2026-12-07 13:55: tighten Biggy's Lab Instruments training). The same
  // opener the INSTRUMENTS buttons use; each pane publishes its own hook (BiggyScope, BiggySigGen, BiggyBench) while open.
  const BIGGY_INSTRUMENTS = {
    oscilloscope: { css: ['/static/biggy-scope.css?v=20261215d'], js: '/static/biggy-scope.js?v=20261216r110', open: 'openScopePane', close: 'closeScopePane', closer: '__biggyScopeClose', hook: 'BiggyScope' },
    signal_generator: { css: ['/static/biggy-scope.css?v=20261215d', '/static/biggy-siggen.css?v=20261206e'], js: '/static/biggy-siggen.js?v=20261216r100', open: 'openSigGenPane', close: 'closeSigGenPane', closer: '__biggySigGenClose', hook: 'BiggySigGen' },
    power_supply: { css: ['/static/biggy-scope.css?v=20261215d', '/static/biggy-bench.css?v=20261206g'], js: '/static/biggy-bench.js?v=20261206h', open: 'openBenchPane', close: 'closeBenchPane', closer: '__biggyBenchClose', hook: 'BiggyBench' },
  };
  async function openBiggyInstrument(key) {
    const d = BIGGY_INSTRUMENTS[key];
    if (!d) throw new Error('unknown instrument');
    for (const css of d.css) await loadBiggySharedAsset('link', css);
    const mod = await import(d.js);
    if (closeBiggyFleetDesktop() === false) return;
    window[d.closer] = () => { window[d.closer] = null; mod[d.close](); };
    mod[d.open](() => { window[d.closer] = null; });
  }
  window.BiggyInstruments = {
    devices: Object.keys(BIGGY_INSTRUMENTS),
    open: openBiggyInstrument,
    which() { return this.devices.find((key) => !!window[BIGGY_INSTRUMENTS[key].hook]) || null; },
    hook(key) { return window[BIGGY_INSTRUMENTS[key]?.hook] || null; },
    close() { const key = this.which(); if (key) window[BIGGY_INSTRUMENTS[key].closer]?.(); },
  };
  // INSTRUMENTS > MICROSCOPE (Rick 2026-12-16): SharpCap on TESLA's USB camera, TESLA's desktop in the pane.
  // One opener for the button and for Biggy (window.BiggyMicroscope).
  async function openBiggyMicroscope() {
    // review 102: an unsaved VULCAN design Rick keeps open means nothing is started on Tesla
    if (closeBiggyFleetDesktop() === false) return { ok: false, detail: 'the open pane was kept; nothing was started' };
    let out = { ok: true, detail: 'SharpCap starting on Tesla' };
    try {
      const r = await window.api('/api/biggy/lab/microscope/open', { method: 'POST', body: '{}' });
      if (!r || !r.ok) out = { ok: false, detail: r?.detail || 'Tesla did not start SharpCap' };
    } catch (error) { out = { ok: false, detail: error.message || 'Tesla unavailable' }; }
    openLabDevPane('machine-tesla', 'MICROSCOPE', 'desktop');
    return out;
  }
  window.BiggyMicroscope = {
    open: openBiggyMicroscope,
    showing: () => document.getElementById('biggyFleetDesktop')?.getAttribute('aria-label') === 'MICROSCOPE development',
    close: () => closeBiggyFleetDesktop(),
  };
  function openLabDevPane(hostId, name, first = 'terminal') {
    if (closeBiggyFleetDesktop() === false) return;
    const panel = document.createElement('section');
    panel.id = 'biggyFleetDesktop';
    panel.className = 'biggy-fleet-desktop biggy-lab-dev';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-label', `${name} development`);
    panel.setAttribute('data-testid', 'biggy-lab-dev');
    const bar = document.createElement('div');
    bar.className = 'biggy-fleet-desktop-bar';
    const title = document.createElement('b');
    title.textContent = name;
    const tabs = document.createElement('div');
    tabs.className = 'biggy-lab-dev-tabs';
    tabs.setAttribute('role', 'tablist');
    const frames = {};
    const buttons = {};
    const show = (kind) => {
      if (!frames[kind]) {
        const frame = document.createElement('iframe');
        frame.title = `${name} ${kind}`;
        frame.setAttribute('data-fleet-desktop-frame', '1');
        frame.setAttribute('referrerpolicy', 'no-referrer');
        frame.setAttribute('allow', 'clipboard-read; clipboard-write');   // Prism desktop paste (Rick 2026-12-16)
        frame.src = `${PRISM_OFFICE_ORIGIN}${PRISM_OFFICE_PATH}?session=${kind}&host=${hostId}`;
        frames[kind] = frame;
        panel.append(frame);
      }
      Object.entries(frames).forEach(([key, frame]) => { frame.hidden = key !== kind; });
      Object.entries(buttons).forEach(([key, button]) => {
        button.setAttribute('aria-selected', String(key === kind));
        button.classList.toggle('is-active', key === kind);
      });
      biggyFleetDesktopFrame = frames[kind];
    };
    [['terminal', 'Terminal'], ['desktop', 'Desktop']].forEach(([kind, label]) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'biggy-fleet-desktop-close';
      button.setAttribute('role', 'tab');
      button.textContent = label;
      button.addEventListener('click', (event) => { event.preventDefault(); show(kind); });
      buttons[kind] = button;
      tabs.append(button);
    });
    const exit = document.createElement('button');
    exit.type = 'button';
    exit.className = 'biggy-fleet-desktop-close';
    exit.setAttribute('aria-label', `Close ${name} pane`);
    exit.textContent = 'Close';
    exit.addEventListener('click', (event) => { event.preventDefault(); closeBiggyFleetDesktop(); });
    bar.append(title, tabs, exit);
    panel.append(bar);
    document.body.append(panel);
    document.body.classList.add('argus-fleet-desktop-active');
    biggyFleetDesktopPanel = panel;
    show(first);
    positionBiggyFleetDesktop();
    installBiggyFleetDesktopLifecycle();
  }

  function fleetButtonTitle(machine) {
    const state = String(machine.state || 'offline').toUpperCase();
    const worker = machine.worker_state ? ` · worker ${machine.worker_state}` : '';
    const action = machine.kind === 'rdp' ? 'Open remote desktop'
      : machine.kind === 'hermes' ? 'Open Smedley Hermes GUI'
      : 'Open TrueNAS login';
    return `${machine.id} · ${state}${worker} · ${action}`;
  }

  function isChiefFleetStaticButton(button) {
    return !!button && button.dataset.fleetChiefStatic === 'true';
  }

  function makeChiefFleetControl() {
    const chief = el('button', 'biggy-fleet-machine biggy-fleet-chief');
    chief.type = 'button';
    chief.id = 'biggyFleetChief';
    chief.dataset.machine = 'CHIEF';
    chief.dataset.fleetChiefStatic = 'true';
    chief.setAttribute('aria-label', 'CHIEF');
    chief.setAttribute('data-testid', 'biggy-fleet-chief');
    chief.title = 'Chief connection not recently verified';
    chief.innerHTML = '<span class="biggy-fleet-state" aria-hidden="true"></span><span>CHIEF</span>';
    return chief;
  }

  function ensureChiefFleetControl(strip) {
    if (!strip) return null;
    let chief = strip.querySelector('[data-fleet-chief-static="true"]');
    if (!chief) {
      chief = makeChiefFleetControl();
      strip.appendChild(chief);
    }
    chief.classList.remove('is-offline', 'is-busy', 'is-error');
    chief.classList.remove('is-online');
    chief.classList.add('biggy-fleet-chief');
    chief.style.order = '1'; // Stable after machines on first load, recovery and rebuild.
    chief.title = 'Chief connection not recently verified';
    chief.setAttribute('aria-label', chief.title);
    window.biggyApplyChiefConnectionIndicator?.(chief);
    return chief;
  }

  function launchFleetMachine(machine) {
    if (!machine) return;
    if (machine.kind === 'hermes') {
      openSmedleyGui();
      return;
    }
    const target = String(machine.launch_url || '');
    if (!target) return;
    if (machine.kind === 'web') {
      window.open(target, 'biggy-plato-truenas', 'noopener,noreferrer');
      return;
    }
    if (machine.kind === 'rdp') {
      openPrismDesktopSession(machine);
      return;
    }
  }


  function positionBiggyPlannerWorkspace() {
    const panel = biggyPlannerWorkspacePanel;
    if (!panel) return;
    const rail = document.querySelector('.biggy-top-rail-group');
    const composer = document.querySelector('#mainChat .composer-wrap')
      || document.getElementById('composerBox')
      || document.querySelector('.composer-wrap');
    const top = Math.max(76, Math.round((rail?.getBoundingClientRect().bottom || 64) + 8));
    let bottom = 132;
    if (composer) {
      const gap = Math.round(window.innerHeight - composer.getBoundingClientRect().top + 8);
      bottom = Math.max(72, gap);
    }
    panel.style.top = `${top}px`;
    panel.style.bottom = `${bottom}px`;
    panel.style.left = '14px';
    panel.style.right = '62px';
  }

  function qualifiedBiggyBriefSource(frame, button) {
    if (!frame || frame !== biggyPlannerWorkspaceFrame || biggyPlannerWorkspaceKind !== 'workspace') return false;
    try {
      return frame.ownerDocument === document && frame.contentWindow.location.origin === location.origin
        && frame.contentWindow.location.pathname === BIGGY_WORKSPACE_URL
        && button === frame.contentDocument.getElementById('open-daily-brief')
        && button.ownerDocument === frame.contentDocument;
    } catch (_err) { return false; }
  }

  function closeBiggyPlannerBrief({ fromHistory = false, restoreFocus = true } = {}) {
    if (!biggyPlannerBriefFrame) return;
    const restore = biggyPlannerBriefRestore;
    const marker = biggyPlannerBriefMarker;
    biggyPlannerBriefFrame.__biggyBriefCollectCleanup?.();
    biggyPlannerBriefFrame.remove();
    biggyPlannerBriefFrame = null;
    biggyPlannerBriefRestore = null;
    biggyPlannerBriefMarker = null;
    if (restore && biggyPlannerWorkspacePanel) {
      restore.frame.style.display = restore.display;
      restore.title.textContent = restore.titleText;
      restore.close.textContent = restore.closeText;
      restore.close.setAttribute('aria-label', restore.closeLabel);
      biggyPlannerWorkspacePanel.setAttribute('aria-label', restore.panelLabel);
      restore.button.setAttribute('aria-expanded', 'false');
      if (restoreFocus) { try { restore.button.focus({preventScroll: true}); } catch (_err) {} }
    }
    if (!fromHistory && history.state?.biggyPlannerBrief === marker) history.back();
  }

  function bindBiggyBriefCollectControl(preview) {
    preview.__biggyBriefCollectCleanup?.();
    let disposed=false, canonical=null, prior=null;
    const close=biggyPlannerWorkspacePanel?.querySelector('#biggyPlannerCloseWorkspace');
    const qualified=()=>{
      try{return !disposed && preview===biggyPlannerBriefFrame && preview.ownerDocument===document
        && preview.isConnected && preview.contentWindow.location.origin===location.origin
        && preview.contentWindow.location.pathname==='/api/biggy/pa/daily-brief/view'
        && close?.isConnected && close.textContent==='Close Brief';}catch(_){return false;}
    };
    if(!qualified())return;
    const childDoc=preview.contentDocument;
    const proxy=document.createElement('button');proxy.type='button';proxy.textContent='Collect now';
    proxy.id='biggyBriefCollectNow';proxy.className='biggy-planner-close-workspace';proxy.disabled=true;
    proxy.setAttribute('aria-label','Collect current Daily Brief');
    proxy.style.cssText='flex:0 0 auto;min-height:36px;padding:6px 12px;margin-right:8px;white-space:nowrap';
    close.parentElement.insertBefore(proxy,close);
    const restore=()=>{if(canonical&&prior){canonical.hidden=prior.hidden;canonical.style.display=prior.display;}canonical=null;prior=null;};
    const sync=()=>{
      if(!qualified() || preview.contentDocument!==childDoc){dispose();return;}
      const nodes=childDoc.querySelectorAll('#daily-brief-preview .brief-collect-btn');
      const next=nodes.length===1?nodes[0]:null;
      if(next!==canonical){restore();canonical=next;if(canonical)prior={hidden:canonical.hidden,display:canonical.style.display};}
      proxy.disabled=!canonical || canonical.disabled;
      proxy.textContent=canonical?.textContent||'Collect now';
      proxy.setAttribute('aria-busy',canonical?.closest('#daily-brief-preview')?.getAttribute('aria-busy')==='true'?'true':'false');
      if(canonical){if(!canonical.hidden)canonical.hidden=true;if(canonical.style.display!=='none')canonical.style.display='none';}
    };
    const click=()=>{sync();if(!disposed && qualified() && canonical && !canonical.disabled)canonical.click();sync();};
    const observer=new MutationObserver(sync);
    function dispose(){if(disposed)return;disposed=true;observer.disconnect();proxy.removeEventListener('click',click);proxy.remove();restore();if(preview.__biggyBriefCollectCleanup===dispose)delete preview.__biggyBriefCollectCleanup;}
    proxy.addEventListener('click',click);
    observer.observe(childDoc,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['disabled','aria-busy']});
    preview.__biggyBriefCollectCleanup=dispose;sync();
  }

  function bindBiggyBriefCurrentRefreshScope(preview) {
    let sid = typeof S !== 'undefined' && S?.session?.profile === 'biggy' ? S.session.session_id : null;
    const qualified = () => {
      try {
        if (preview !== biggyPlannerBriefFrame || preview.ownerDocument !== document
          || preview.contentWindow.location.origin !== location.origin
          || preview.contentWindow.location.pathname !== '/api/biggy/pa/daily-brief/view'
          || typeof S === 'undefined' || S.activeProfile !== 'biggy' || S._bootReady === false
          || S.busy || S.activeStreamId || S.session?.active_stream_id || S.session?.is_streaming
          || S.session?.pending_user_message || S._loadingSessionId
          || (typeof _loadingSessionId !== 'undefined' && _loadingSessionId)) return false;
        const composer = document.getElementById('msg');
        return !!composer && !composer.disabled && composer.value === ''
          && !(Array.isArray(S.pendingFiles) && S.pendingFiles.length) && !window._hasPendingSelections?.();
      } catch (_) { return false; }
    };
    const current = () => {
      if (!qualified() || !sid || !S.session || S.session.session_id !== sid
        || S.session.profile !== 'biggy' || S.session.read_only || S.session.readonly) return null;
      return {profile:'biggy', session_id:sid};
    };
    try {
      if (preview !== biggyPlannerBriefFrame || preview.ownerDocument !== document
        || preview.contentWindow.location.origin !== location.origin
        || preview.contentWindow.location.pathname !== '/api/biggy/pa/daily-brief/view') return;
      preview.contentWindow.__biggyBriefCurrentRefreshScope = current;
      preview.contentWindow.__biggyPrepareBriefCurrentRefreshScope = async ({independentFrom} = {}) => {
        if (!qualified() || (sid && !current())) throw new Error('brief_parent_changed');
        if (independentFrom && (typeof independentFrom !== 'string' || S.session?.session_id !== independentFrom)) throw new Error('brief_parent_changed');
        if (S.session && (S.session.profile !== 'biggy' || S.session.read_only || S.session.readonly)) throw new Error('brief_parent_unavailable');
        if (S.session && !independentFrom) {
          sid = S.session.session_id;
        } else {
          if ((!independentFrom && ((Array.isArray(S.messages) && S.messages.length) || (Array.isArray(S.toolCalls) && S.toolCalls.length)))
            || typeof newSession !== 'function' || (typeof _newSessionInFlight !== 'undefined' && _newSessionInFlight)) throw new Error('brief_parent_unavailable');
          // Only the explicit Collect now click reaches the canonical New Conversation path.
          // Any owner interaction while it is preparing cancels collection admission.
          let changed = false;
          const cancel = () => { changed = true; };
          const events = ['pointerdown', 'keydown', 'input', 'popstate'];
          for (const event of events) window.addEventListener(event, cancel, true);
          try { await newSession(false, {worktree:false}); }
          finally { for (const event of events) window.removeEventListener(event, cancel, true); }
          if (changed || !qualified() || !S.session || S.session.profile !== 'biggy'
            || (Array.isArray(S.session.messages) && S.session.messages.length)) throw new Error('brief_parent_changed');
          sid = S.session.session_id;
        }
        const value = current();
        if (!value) throw new Error('brief_parent_unavailable');
        return value;
      };
    } catch (_) { return; }
  }

  window.biggyWorkspaceTaskReviewContext = function biggyWorkspaceTaskReviewContext() {
    try {
      const sid = S && S.session && S.session.session_id;
      if (typeof sid !== 'string' || !sid || S.session.profile !== 'biggy' || S.activeProfile !== 'biggy'
          || S.busy || S.activeStreamId
          || (typeof _loadingSessionId !== 'undefined' && _loadingSessionId && _loadingSessionId !== sid)
          || (S._loadingSessionId && S._loadingSessionId !== sid)) return null;
      return {profile:'biggy', session_id:sid};
    } catch (_) { return null; }
  };

  function bindBiggyBriefPlannerReview(preview) {
    bindBiggyBriefCurrentRefreshScope(preview);
    if(typeof S==='undefined' || !S.session || S.session.profile!=='biggy' || S.activeProfile!=='biggy') return;
    const sid=S.session.session_id;
    if(typeof sid!=='string' || !sid) return;
    const qualified=()=>{
      try{return preview===biggyPlannerBriefFrame && preview.ownerDocument===document
        && preview.contentWindow.location.origin===location.origin
        && preview.contentWindow.location.pathname==='/api/biggy/pa/daily-brief/view';}
      catch(_err){return false;}
    };
    if(!qualified()) return;
    preview.contentWindow.__biggyPrepareBriefPlannerReview=payload=>{
      const unchanged={prepared:false,message:'The conversation or source changed. Nothing was sent; the saved Brief is unchanged.'};
      if(!qualified() || !S.session || S.session.session_id!==sid || S.session.profile!=='biggy'
        || S.activeProfile!=='biggy' || S.busy || S.activeStreamId) return unchanged;
      const keys=['schema','profile','local_date','run_id','snapshot_revision','evidence_cutoff','planner_observed_at','native_identity_qualified'];
      const clock=value=>value===null || typeof value==='string' && value.length<=80
        && /^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));
      if(!payload || typeof payload!=='object' || Array.isArray(payload)
        || Object.keys(payload).length!==keys.length || keys.some(key=>!Object.hasOwn(payload,key))
        || payload.schema!=='biggy.brief-planner-handoff.v1' || payload.profile!=='biggy'
        || !/^\d{4}-\d{2}-\d{2}$/.test(payload.local_date)
        || payload.run_id!=='daily-brief:'+payload.local_date
        || !/^[a-f0-9]{64}$/.test(payload.snapshot_revision)
        || !clock(payload.evidence_cutoff) || !clock(payload.planner_observed_at)
        || typeof payload.native_identity_qualified!=='boolean') return unchanged;
      const composer=document.getElementById('msg');
      if(!composer || typeof composer.value!=='string' || composer.disabled) return unchanged;
      if(composer.value.length) return {prepared:false,message:'Your existing Biggy draft is retained. Nothing was sent. Finish or clear that draft before preparing this review.'};
      composer.value='Review the current Office Planner through the existing governed Core path. Return exact record IDs, native revisions and source observation time for open and waiting tasks. '
        +'Saved Daily Brief '+payload.local_date+' (snapshot '+payload.snapshot_revision+', evidence cutoff '+(payload.evidence_cutoff||'unknown')
        +', Planner observed '+(payload.planner_observed_at||'unknown')+') is historical context only. '
        +(payload.native_identity_qualified?'Saved rows include native identity; verify current revisions separately. ':'Saved row native identity/revision is unavailable; do not infer it from titles or legacy IDs. ')
        +'Do not infer owner approvals or rewrite the saved Brief.';
      composer.dispatchEvent(new Event('input',{bubbles:true}));
      closeBiggyPlannerBrief({restoreFocus:false});
      composer.focus({preventScroll:true});
      return {prepared:true,message:'Review prepared in Biggy. Nothing was sent; submit only when ready.'};
    };
    preview.contentWindow.__biggyReviewBriefSourceTask=payload=>{
      const unavailable={opened:false,message:'The source review is unavailable for this conversation or saved record. Nothing was changed.'};
      if(!qualified() || !S.session || S.session.session_id!==sid || S.session.profile!=='biggy'
        || S.activeProfile!=='biggy' || S.busy || S.activeStreamId
        || (typeof _loadingSessionId!=='undefined' && _loadingSessionId && _loadingSessionId!==sid)
        || (S._loadingSessionId && S._loadingSessionId!==sid)) return unavailable;
      const keys=['schema','profile','namespace','record_id','native_revision','canonical_source_id','local_date','run_id','snapshot_revision','evidence_cutoff','planner_observed_at'];
      const clock=value=>value===null || typeof value==='string' && value.length<=80
        && /^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));
      if(!payload || typeof payload!=='object' || Array.isArray(payload)
        || Object.keys(payload).length!==keys.length || keys.some(key=>!Object.hasOwn(payload,key))
        || payload.schema!=='biggy.brief-source-task-review.v1' || payload.profile!=='biggy' || payload.namespace!=='office_planner'
        || typeof payload.record_id!=='string' || !/^[A-Za-z0-9_-]{1,128}$/.test(payload.record_id)
        || !Number.isSafeInteger(payload.native_revision) || payload.native_revision<1
        || payload.canonical_source_id!=='office_planner:biggy:'+payload.record_id
        || !/^\d{4}-\d{2}-\d{2}$/.test(payload.local_date)
        || payload.run_id!=='daily-brief:'+payload.local_date
        || !/^[a-f0-9]{64}$/.test(payload.snapshot_revision)
        || !clock(payload.evidence_cutoff) || !clock(payload.planner_observed_at)) return unavailable;
      document.getElementById('biggyBriefSourceTaskReview')?.close();
      const modal=document.createElement('dialog');modal.id='biggyBriefSourceTaskReview';
      modal.setAttribute('aria-label','Review Office Planner source task');
      modal.style.cssText='width:min(900px,94vw);height:88vh;background:#071118;color:#d9e9ed;padding:12px;border:1px solid #305360';
      const note=document.createElement('p');
      note.textContent='Office Planner record '+payload.record_id+' · saved version '+payload.native_revision+'. Current identity/version will be checked before editing. This does not approve or apply changes; the saved Brief is preserved.';
      const close=document.createElement('button');close.type='button';close.textContent='Return to Brief';close.onclick=()=>modal.close();
      const frame=document.createElement('iframe');frame.title='Office Planner exact source task review';
      frame.src='/static/office-planner/index.html?'+new URLSearchParams({review_task:payload.record_id,review_version:String(payload.native_revision),review_session:sid});
      frame.style.cssText='display:block;width:100%;height:calc(100% - 90px);border:0';
      modal.append(note,close,frame);modal.addEventListener('close',()=>modal.remove(),{once:true});
      document.body.appendChild(modal);modal.showModal();
      return {opened:true,message:'Source task review opened. Nothing changes until you explicitly save in Office Planner; no approval or execution was granted.'};
    };
  }

  function openBiggyPlannerBrief(frame, button) {
    if (biggyPlannerHealth?.isOpen) return false;
    if (!qualifiedBiggyBriefSource(frame, button) || biggyPlannerBriefFrame) return false;
    closeBiggyPlannerWhiteboard({restoreFocus: false});
    const panel = biggyPlannerWorkspacePanel;
    const title = panel.querySelector('.biggy-planner-workspace-bar b');
    const close = panel.querySelector('#biggyPlannerCloseWorkspace');
    if (!title || !close) return false;
    biggyPlannerBriefRestore = {frame, button, title, close, display: frame.style.display,
      titleText: title.textContent, closeText: close.textContent, closeLabel: close.getAttribute('aria-label'),
      panelLabel: panel.getAttribute('aria-label')};
    frame.style.display = 'none';
    title.textContent = 'Daily Brief';
    close.textContent = 'Close Brief';
    close.setAttribute('aria-label', 'Close Brief');
    panel.setAttribute('aria-label', 'Daily Brief');
    const preview = document.createElement('iframe');
    preview.id = 'biggyPlannerBriefFrame';
    preview.title = 'Saved Daily Brief';
    preview.src = '/api/biggy/pa/daily-brief/view';
    preview.addEventListener('load', () => {
      preview.__biggyBriefCollectCleanup?.();
      if (preview !== biggyPlannerBriefFrame) return;
      try {
        if (preview.contentWindow.location.origin !== location.origin
            || preview.contentWindow.location.pathname !== '/api/biggy/pa/daily-brief/view') return;
        bindBiggyBriefPlannerReview(preview);
        bindBiggyBriefCollectControl(preview);
        preview.contentDocument.addEventListener('keydown', event => {
          if (event.key === 'Escape' && !event.defaultPrevented) {
            event.preventDefault(); closeBiggyPlannerBrief();
          }
        });
      } catch (_err) { /* Parent Close remains available on an auth redirect. */ }
    });
    biggyPlannerBriefFrame = preview;
    biggyPlannerBriefMarker = 'brief-' + Date.now();
    history.pushState({...history.state, biggyPlannerBrief: biggyPlannerBriefMarker}, '', location.href);
    panel.appendChild(preview);
    button.setAttribute('aria-expanded', 'true');
    positionBiggyPlannerWorkspace();
    close.focus({preventScroll: true});
    return true;
  }

  async function bindBiggyParentHealth(frame) {
    biggyPlannerHealth?.dispose();
    biggyPlannerHealth = null;
    const brief = frame.contentDocument?.getElementById('open-daily-brief');
    if (!qualifiedBiggyBriefSource(frame, brief)) return;
    try {
      const health = await import(`/static/biggy-health.js?v=${encodeURIComponent(BUILD_ID)}-health-7c2ca1ed0291be1555b7`);
      if (!qualifiedBiggyBriefSource(frame, brief)) return;
      biggyPlannerHealth?.dispose();
      biggyPlannerHealth = health.bindWorkspaceHealth(frame, {
        panel: biggyPlannerWorkspacePanel,
        isCurrent: () => qualifiedBiggyBriefSource(frame, brief),
        prepare: () => {
          if (biggyPlannerBriefFrame) return false;
          closeBiggyPlannerWhiteboard({restoreFocus: false});
          return true;
        },
      });
    } catch (_) { /* Workspace and Brief remain usable if the Health asset is unavailable. */ }
  }

  function bindBiggyParentBrief(frame) {
    let button;
    try { button = frame.contentDocument.getElementById('open-daily-brief'); } catch (_err) { return; }
    if (!qualifiedBiggyBriefSource(frame, button) || button.dataset.biggyParentBriefBound) return;
    button.dataset.biggyParentBriefBound = 'true';
    button.addEventListener('click', event => {
      if (!qualifiedBiggyBriefSource(frame, button)) return;
      event.preventDefault(); event.stopImmediatePropagation();
      openBiggyPlannerBrief(frame, button);
    }, true);
  }

  // SOL06: read actual embedded owners; a mounted clean Workspace is not an unsaved editor.
  let personalWorkspaceLease = null,workspaceOpeningLease=null;
  const workspaceReasonText = Object.freeze({
    workspace_state_unavailable:'Workspace has not finished opening or its safety state is unavailable',
    workspace_unsaved_goal:'the unsaved Daily goal needs preserving',
    workspace_unsaved_notes:'the unsaved Notes draft needs preserving',
    workspace_unsaved_draft:'the unsaved Workspace draft needs preserving',
    workspace_upload_pending:'the selected or pending Workspace upload needs preserving',
    workspace_operation_pending:'the ongoing Workspace operation needs preserving',
    workspace_editor_open:'the open Workspace editor needs preserving',
    workspace_dialog_open:'the open Workspace dialog needs preserving',
    workspace_scope_changed:'the Workspace instance or conversation changed',
  });
  function inspectBiggyWorkspace(frame=biggyPlannerWorkspaceFrame, {allowDaily=true}={}) {
    const waiting=()=>workspaceOpeningLease?.panel===biggyPlannerWorkspacePanel&&workspaceOpeningLease.frame===frame&&workspaceOpeningLease.sid===currentOriginalToolsSessionId()&&workspaceOpeningLease.until>Date.now();
    const stop=reason=>({waiting:waiting(),waitingAction:waiting()?workspaceOpeningLease.action:'',known:reason!=='workspace_state_unavailable',dirty:!['workspace_operation_pending','workspace_upload_pending'].includes(reason),pending:['workspace_operation_pending','workspace_upload_pending'].includes(reason),reason});
    if(!biggyPlannerWorkspacePanel||biggyPlannerWorkspaceKind!=='workspace')return {known:true,dirty:false,pending:false,reason:''};
    let doc;
    try {
      if(frame!==biggyPlannerWorkspaceFrame||frame?.ownerDocument!==document||!frame.isConnected||frame.contentWindow.location.origin!==location.origin||frame.contentWindow.location.pathname!==BIGGY_WORKSPACE_URL)return stop('workspace_state_unavailable');
      doc=frame.contentDocument;const app=doc?.getElementById('app');if(!app||app.hidden)return stop('workspace_state_unavailable');
    }catch(_){return stop('workspace_state_unavailable');}
    const briefing=doc.getElementById('app').__biggyWorkspaceBriefingSafety?.();
    if(briefing?.busy||briefing?.pending||doc.querySelector('[aria-busy="true"],[data-operation-pending="true"]'))return stop('workspace_operation_pending');
    // The installed SharedTaskClient retains exact scoped mutation envelopes before submission.
    try{const storage=frame.contentWindow.sessionStorage,prefix='biggy-workspace-pending:'+location.origin+':'+BIGGY_WORKSPACE_URL+':workspace:';
      for(let i=0;i<storage.length;i++){const key=storage.key(i);if(key?.startsWith(prefix)&&/^[a-f0-9]{32}$/.test(key.slice(prefix.length))&&storage.getItem(key))return stop('workspace_operation_pending');}
    }catch(_){return stop('workspace_state_unavailable');}
    if([...doc.querySelectorAll('input[type="file"]')].some(n=>n.files?.length))return stop('workspace_upload_pending');
    const goal=doc.querySelector('.daily-paper-goal');
    if(goal){if(typeof goal.__dailyGoalHasUnsaved!=='function')return stop('workspace_state_unavailable');if(goal.__dailyGoalHasUnsaved())return stop('workspace_unsaved_goal');}
    for(const root of doc.querySelectorAll('.notes-workspace')){
      if(typeof root.__biggyNotesSafety==='function'){
        const state=root.__biggyNotesSafety();if(state.pending||state.busy)return stop('workspace_operation_pending');if(state.dirty)return stop('workspace_unsaved_notes');
      }else if(root.querySelector('form:not([hidden])'))return stop('workspace_editor_open');
    }
    if(doc.querySelector('[data-dirty="true"]'))return stop('workspace_unsaved_draft');
    if([...doc.querySelectorAll('.daily-paper-notes-box')].some(n=>String(n.value||'').trim()))return stop('workspace_unsaved_notes');
    for(const entry of doc.querySelectorAll('.daily-appointment-entry')){const state=entry.__biggyWorkspaceEntrySafety?.();if(state?.pending)return stop('workspace_operation_pending');if(state?.dirty)return stop('workspace_unsaved_draft');}
    if([...doc.querySelectorAll('#capture-title,#capture-notes,#task-title,#project-name')].some(n=>String(n.value||'').trim()))return stop('workspace_unsaved_draft');
    const open=[...doc.querySelectorAll('dialog[open],[aria-modal="true"]')].filter(n=>!!(n.offsetWidth||n.offsetHeight||n.getClientRects().length));
    // 2026-11-27 (Rick): a clean Notes, Content or Library dialog is not unsaved work. Their unsaved and busy states
    // are checked above; only other dialogs block here. Left in, this refused the Notes open's own readiness check
    // and every request after a Notes dialog was up.
    const tabDialogs=['biggy-workspace-notes-dialog','biggy-workspace-content-dialog','library-search-dialog'];
    if(open.some(n=>!(allowDaily&&n.id==='workspace-daily-dialog')&&!tabDialogs.includes(n.id)))return stop('workspace_dialog_open');
    if(doc.querySelector('.daily-paper-goal details[open],.daily-office-entry:not([hidden]),.daily-appointment-entry:not([hidden])'))return stop('workspace_editor_open');
    return {known:true,dirty:false,pending:false,reason:''};
  }
  function preserveBiggyWorkspace() {
    const state=inspectBiggyWorkspace();if(!state.known||state.dirty||state.pending){
      throw Error(state.reason||'workspace_state_unavailable');
    }
  }
  window.BiggyWorkspaceSafety=Object.freeze({
    inspect:inspectBiggyWorkspace,
    beginOpen:action=>{workspaceOpeningLease={panel:biggyPlannerWorkspacePanel,frame:biggyPlannerWorkspaceFrame,sid:currentOriginalToolsSessionId(),action,until:Date.now()+12000};},
    finishOpen:()=>{workspaceOpeningLease=null;},
    claimOwner:()=>{personalWorkspaceLease=null;},
    describe:reason=>workspaceReasonText[reason]||'',
  });

  function closeBiggyPlannerWorkspace({ restorePlanner = true, restoreFocus = true } = {}) {
    if(biggyPlannerWorkspaceKind==='workspace')preserveBiggyWorkspace();
      documentPresentationSurfaceSerial++;
    if (biggyPlannerHealth?.isOpen && restorePlanner && restoreFocus) {
      biggyPlannerHealth.close();
      return;
    }
    if (biggyPlannerBriefFrame) {
      closeBiggyPlannerBrief({fromHistory: true, restoreFocus});
      if (restorePlanner && restoreFocus) return;
    }
    biggyPlannerHealth?.dispose();
    biggyPlannerHealth = null;
    closeBiggyPlannerWhiteboard({restoreFocus: false});
    if (biggyWorkshopDock) { closeBiggyWorkshop(restoreFocus); if (restorePlanner && restoreFocus) return; }
    personalWorkspaceLease=null;workspaceOpeningLease=null;
    const panel = biggyPlannerWorkspacePanel;
    const restore = biggyPlannerWorkspaceRestore;
    const closingKind = biggyPlannerWorkspaceKind;
    panel?.__biggyArmory?.dispose();
    panel?.__biggyREA?.dispose();
    panel?.__biggyCalc?.dispose();
    panel?.__biggyPhotometrics?.dispose();
    panel?.__referenceRailObserver?.disconnect();
    if (closingKind === 'uglys-reference' && biggyPlannerWorkspaceFrame) biggyPlannerWorkspaceFrame.src = 'about:blank';
    document.body.classList.remove(PLANNER_WORKSPACE_BODY_CLASS);
    if (panel && panel.parentNode) {
      if (closingKind === 'whiteboard' && biggyWhiteboardSession?.panel === panel) {
        panel.style.display = 'none';
        panel.id = 'biggyRetainedWhiteboard';
        panel.setAttribute('aria-hidden', 'true');
        panel.inert = true;
      } else panel.remove();
    }
    biggyPlannerWorkspacePanel = null;
    biggyPlannerWorkspaceFrame = null;
    biggyPlannerWorkspaceRestore = null;
    biggyPlannerWorkspaceKind = '';

    const whiteboardBtn = document.getElementById('biggyPlannerOpenWhiteboard');
    if (whiteboardBtn) whiteboardBtn.setAttribute('aria-expanded', 'false');
    const openBtn = document.getElementById('biggyPlannerOpenWorkspace');
    if (openBtn) openBtn.setAttribute('aria-expanded', 'false');

    if (restorePlanner && restore) {
      const dlg = document.getElementById('biggyTravelMapDialog');
      if (dlg) {
        const category = restore.category || 'planner';
        if (typeof dlg.__biggySetActiveCategory === 'function') {
          dlg.__biggySetActiveCategory(category, { open: !restore.collapsed });
        }
        if (typeof dlg.__biggySetCollapsed === 'function') {
          dlg.__biggySetCollapsed(!!restore.collapsed);
        }
      }
    }
    if (restoreFocus) {
      const focusTarget = (['photometrics-quick','photometrics-studio'].includes(closingKind) ? panel?.__photometricsTrigger : closingKind === 'uglys-reference' ? panel?.__referenceTrigger : closingKind === 'biggycalc' ? panel?.__calcTrigger : ['rea', 'rea-software', 'rea-workspace'].includes(closingKind)
        ? panel?.__reaTrigger
        : closingKind === 'armory'
        ? panel?.__armoryTrigger
        : closingKind === 'whiteboard'
        ? document.getElementById('biggyPlannerOpenWhiteboard')
        : document.getElementById('biggyPlannerOpenWorkspace'))
        || document.getElementById('biggyTravelMapClose');
      const focusCandidates = [focusTarget, document.getElementById('msg'), document.querySelector('#biggyHermesStrip .biggy-hermes-tools')];
      for (const target of focusCandidates) {
        if (!target?.isConnected || target.closest('[hidden], [inert], [aria-hidden="true"]') || target.matches(':disabled') || !target.getClientRects().length) continue;
        const style = getComputedStyle(target);
        if (style.visibility === 'hidden' || style.visibility === 'collapse' || style.display === 'none') continue;
        try {
          target.focus({preventScroll:true});
          if (document.activeElement === target) break;
        } catch (_err) { /* Try the next visible return target. */ }
      }
    }
  }

  function openBiggyCentralSurface(kind) {
      documentPresentationSurfaceSerial++;
    const mode = ['whiteboard', 'armory', 'rea', 'rea-software', 'rea-workspace', 'biggycalc', 'uglys-reference', 'photometrics-quick', 'photometrics-studio'].includes(kind) ? kind : 'workspace';
    if (biggyPlannerWorkspacePanel && biggyPlannerWorkspaceKind === mode) {
      closeBiggyPlannerWorkspace({ restorePlanner: true, restoreFocus: true });
      return;
    }
    if (biggyPlannerWorkspacePanel) {
      closeBiggyPlannerWorkspace({ restorePlanner: false, restoreFocus: false });
    }
    const dlg = document.getElementById('biggyTravelMapDialog');
    biggyPlannerWorkspaceRestore = {
      category: (dlg && dlg.getAttribute('data-active-category')) || 'planner',
      collapsed: !!(dlg && dlg.classList.contains('is-collapsed')),
    };
    // Collapse the Planner pop-out while the central surface owns the galaxy
    // region; PA rail stays as-is. State is restored on close.
    if (dlg && typeof dlg.__biggySetCollapsed === 'function') {
      dlg.__biggySetCollapsed(true);
    }

    if (mode === 'whiteboard' && biggyWhiteboardSession) {
      const session = biggyWhiteboardSession;
      session.panel.id = 'biggyPlannerWorkspace';
      session.panel.style.display = '';
      session.panel.removeAttribute('aria-hidden');
      session.panel.inert = false;
      biggyPlannerWorkspacePanel = session.panel;
      biggyPlannerWorkspaceFrame = session.landing;
      biggyPlannerWorkspaceKind = mode;
      document.body.classList.add(PLANNER_WORKSPACE_BODY_CLASS);
      document.getElementById('biggyPlannerOpenWhiteboard')?.setAttribute('aria-expanded', 'true');
      positionBiggyPlannerWorkspace();
      session.exit.focus();
      return;
    }

    const {panel, frame, exit} = createBiggyCentralSurfacePanel(mode);
    panel.id = 'biggyPlannerWorkspace';
    document.body.classList.add(PLANNER_WORKSPACE_BODY_CLASS);
    biggyPlannerWorkspacePanel = panel;
    biggyPlannerWorkspaceFrame = frame;
    biggyPlannerWorkspaceKind = mode;

    const openBtn = document.getElementById('biggyPlannerOpenWorkspace');
    if (openBtn) openBtn.setAttribute('aria-expanded', mode === 'workspace' ? 'true' : 'false');
    const whiteboardBtn = document.getElementById('biggyPlannerOpenWhiteboard');
    if (whiteboardBtn) whiteboardBtn.setAttribute('aria-expanded', mode === 'whiteboard' ? 'true' : 'false');
    positionBiggyPlannerWorkspace();
    try { exit.focus(); } catch (_err) { /* ignore */ }
    installBiggyPlannerWorkspaceLifecycle();
  }

  // The Workspace iframe never moves or navigates when Whiteboard opens.
  // Keep both documents alive, including selected task and manual review drafts.
  function qualifiedBiggyWhiteboardSource(frame, button) {
    if (!frame || frame !== biggyPlannerWorkspaceFrame || biggyPlannerWorkspaceKind !== 'workspace') return false;
    try {
      return frame.ownerDocument === document && frame.contentWindow.location.origin === location.origin
        && frame.contentWindow.location.pathname === BIGGY_WORKSPACE_URL
        && button === frame.contentDocument.getElementById('open-planner-whiteboard')
        && button.ownerDocument === frame.contentDocument;
    } catch (_err) { return false; }
  }

  function positionBiggyPlannerWhiteboard() {
    const dock = biggyPlannerWhiteboardDock;
    if (!dock || !biggyWhiteboardSession?.panel) return;
    const rect = dock.panel.getBoundingClientRect();
    const board = biggyWhiteboardSession.panel;
    if (!dock.workspaceHidden) {
      dock.prevFrameDisplay = dock.frame.style.display || '';
      dock.frame.style.display = 'none';
      dock.workspaceHidden = true;
    }
    board.style.top = `${Math.round(rect.top)}px`;
    board.style.bottom = `${Math.max(0, Math.round(window.innerHeight - rect.bottom))}px`;
    board.style.left = `${Math.round(rect.left)}px`;
    board.style.right = `${Math.max(0, Math.round(window.innerWidth - rect.right))}px`;
    board.style.width = '';
    board.style.zIndex = '118';
  }

  function closeBiggyPlannerWhiteboard({restoreFocus = true} = {}) {
    const dock = biggyPlannerWhiteboardDock;
    if (!dock) return;
    biggyPlannerWhiteboardDock = null;
    const session = biggyWhiteboardSession;
    session.panel.style.display = 'none';
    session.panel.id = 'biggyRetainedWhiteboard';
    session.panel.setAttribute('aria-hidden', 'true');
    session.panel.setAttribute('role', 'dialog');
    session.panel.setAttribute('aria-modal', 'true');
    session.panel.inert = true;
    session.panel.style.zIndex = '';
    if (dock.workspaceHidden) {
      dock.frame.style.display = dock.prevFrameDisplay || '';
      dock.workspaceHidden = false;
    }
    dock.frame.style.width = dock.width;
    dock.frame.style.flex = dock.flex;
    dock.button.setAttribute('aria-expanded', 'false');
    if (restoreFocus && dock.button.isConnected) {
      try { dock.button.focus({preventScroll: true}); } catch (_err) { /* detached host */ }
    }
  }

  function openBiggyPlannerWhiteboard(frame, button) {
    if (!qualifiedBiggyWhiteboardSource(frame, button) || biggyPlannerBriefFrame) return false;
    if (biggyPlannerWhiteboardDock) { closeBiggyPlannerWhiteboard(); return true; }
    if (!biggyWhiteboardSession) createBiggyCentralSurfacePanel('whiteboard');
    const session = biggyWhiteboardSession;
    biggyPlannerWhiteboardDock = {panel: biggyPlannerWorkspacePanel, frame, button,
      width: frame.style.width, flex: frame.style.flex, workspaceHidden: false, prevFrameDisplay: ''};
    session.panel.id = 'biggyPlannerDockedWhiteboard';
    session.panel.style.display = '';
    session.panel.removeAttribute('aria-hidden');
    session.panel.setAttribute('role', 'region');
    session.panel.removeAttribute('aria-modal');
    session.panel.inert = false;
    button.setAttribute('aria-expanded', 'true');
    positionBiggyPlannerWhiteboard();
    session.exit.focus();
    return true;
  }

  function bindBiggyParentWhiteboard(frame) {
    let button;
    try { button = frame.contentDocument?.getElementById('open-planner-whiteboard'); }
    catch (_err) { return; }
    if (!qualifiedBiggyWhiteboardSource(frame, button) || button.dataset.biggyParentWhiteboardBound) return;
    button.dataset.biggyParentWhiteboardBound = 'true';
    button.disabled = false;
    button.addEventListener('click', event => {
      if (!qualifiedBiggyWhiteboardSource(frame, button)) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      openBiggyPlannerWhiteboard(frame, button);
    }, true);
    // Key events inside a same-origin iframe do not bubble to the host.
    frame.contentDocument.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !event.defaultPrevented && biggyPlannerWhiteboardDock?.frame === frame) {
        event.preventDefault(); closeBiggyPlannerWhiteboard();
      }
    });
  }

  function positionBiggyWorkshop() {
    if (!biggyWorkshopDock) return;
    const rect = biggyWorkshopDock.host.getBoundingClientRect();
    Object.assign(biggyWorkshopDock.panel.style,{top:rect.top+'px',left:rect.left+'px',right:(innerWidth-rect.right)+'px',bottom:(innerHeight-rect.bottom)+'px',zIndex:'118'});
  }
  function closeBiggyWorkshop(restoreFocus=true) {
    const dock=biggyWorkshopDock;if(!dock)return;biggyWorkshopDock=null;
    dock.panel.__biggyWorkshop?.dispose();dock.panel.remove();dock.frame.style.display=dock.display;
    dock.button.setAttribute('aria-expanded','false');if(restoreFocus)dock.button.focus({preventScroll:true});
  }
  async function openBiggyWorkshop(event) {
    const frame=biggyPlannerWorkspaceFrame;
    if(biggyWorkshopOpening||biggyWorkshopDock||biggyPlannerWorkspaceKind!=='workspace'||event.source!==frame?.contentWindow||biggyPlannerBriefFrame||biggyPlannerWhiteboardDock)return;
    let button;try{if(frame.contentWindow.location.pathname!==BIGGY_WORKSPACE_URL)return;button=frame.contentDocument.getElementById('biggy-workshop-open');}catch(_){return;}
    if(!button)return;biggyWorkshopOpening=true;
    try {
      const r=await fetch('/api/biggy/workshop/capabilities',{credentials:'same-origin'});if(!r.ok||(await r.json()).enabled!==true)return;
      await loadBiggyCalcAsset('link','/static/biggy-workshop.css?v=20261111-saved3');
      await loadBiggyCalcAsset('script','/static/biggy-workshop.js?v=20261111-saved3');
      if(frame!==biggyPlannerWorkspaceFrame||!button.isConnected)return;
      const {panel,exit}=createBiggyCentralSurfacePanel('workshop');panel.id='biggyWorkshopSurface';
      biggyWorkshopDock={host:biggyPlannerWorkspacePanel,frame,button,panel,display:frame.style.display};
      frame.style.display='none';button.setAttribute('aria-expanded','true');positionBiggyWorkshop();exit.focus();
    } finally {biggyWorkshopOpening=false;}
  }

  function createBiggyCentralSurfacePanel(mode) {
    const isREA = ['rea', 'rea-software', 'rea-workspace'].includes(mode);
    const isSoftware = mode === 'rea-software';
    const isReaWorkspace = mode === 'rea-workspace';
    const isBiggyCalc = mode === 'biggycalc';
    const isPhotometrics = ['photometrics-quick','photometrics-studio'].includes(mode);
    const photometricsTitle = mode === 'photometrics-studio' ? 'Visual IES' : 'Luminous';
    const isUglys = mode === 'uglys-reference';
    const panel = document.createElement('section');
    panel.id = mode === 'whiteboard' ? 'biggyRetainedWhiteboard' : 'biggyPlannerWorkspace';
    panel.className = 'biggy-planner-workspace';
    panel.setAttribute('role', ['armory','rea','rea-software','rea-workspace','biggycalc','uglys-reference','photometrics-quick','photometrics-studio'].includes(mode) ? 'region' : 'dialog');
    if (!['armory','rea','rea-software','rea-workspace','biggycalc','uglys-reference','photometrics-quick','photometrics-studio'].includes(mode)) panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('data-surface-kind', mode);
    panel.setAttribute(
      'aria-label',
      isPhotometrics ? photometricsTitle : isUglys ? 'Ugly’s References' : isBiggyCalc ? 'PhaseWorks electrical engineering calculator' : isReaWorkspace ? 'Biggy REA Workspace' : isSoftware ? 'Biggy Software Analysis' : mode === 'rea' ? 'Biggy Website Analysis' : mode === 'armory' ? 'Biggy Tool Armory' : mode === 'whiteboard' ? 'Whiteboard' : 'Biggy Workspace',
    );
    panel.setAttribute('data-testid', isPhotometrics ? 'biggy-' + mode + '-pane' : isUglys ? 'biggy-uglys-reference-pane' : isBiggyCalc ? 'biggycalc-pane' : isReaWorkspace ? 'biggy-rea-workspace-pane' : isSoftware ? 'biggy-rea-software-pane' : mode === 'rea' ? 'biggy-rea-website-pane' : mode === 'armory' ? 'biggy-tool-armory-pane' : mode === 'whiteboard'
      ? 'biggy-visual-whiteboard'
      : 'biggy-planner-workspace');

    const bar = document.createElement('div');
    bar.className = 'biggy-planner-workspace-bar';
    const title = document.createElement('b');
    title.textContent = isPhotometrics ? photometricsTitle : isUglys ? 'UGLY’S REFERENCES' : isBiggyCalc ? 'PhaseWorks' : isReaWorkspace ? 'REA · Software Investigation' : isSoftware ? 'Software Analysis · REA' : mode === 'rea' ? 'Website Analysis · REA' : mode === 'armory' ? 'Tool Armory · Biggy' : mode === 'whiteboard' ? 'Whiteboard' : 'Biggy Workspace';
    if (isUglys) { title.style.color = '#75e5b8'; title.style.fontWeight = '800'; }
    const exit = document.createElement('button');
    exit.type = 'button';
    exit.id = isPhotometrics ? 'biggyPhotometricsClose' : isUglys ? 'biggyUglysReferenceClose' : isBiggyCalc ? 'biggyCalcClose' : isReaWorkspace ? 'biggyReaWorkspaceClose' : isSoftware ? 'biggyReaSoftwareClose' : mode === 'rea' ? 'biggyReaWebsiteClose' : mode === 'armory' ? 'biggyArmoryClose' : mode === 'whiteboard' ? 'biggyPlannerCloseWhiteboard' : 'biggyPlannerCloseWorkspace';
    exit.className = 'biggy-planner-close-workspace';
    exit.setAttribute('data-testid', 'biggy-planner-close-workspace');
    exit.setAttribute('aria-label', isPhotometrics ? 'Close ' + photometricsTitle : isUglys ? 'Close References' : isBiggyCalc ? 'Close PhaseWorks' : isREA ? 'Close Analysis' : mode === 'armory' ? 'Close Armory' : mode === 'whiteboard' ? 'Close Whiteboard' : 'Close Workspace');
    exit.textContent = isPhotometrics ? 'Close ' + photometricsTitle : isUglys ? 'Close References' : isBiggyCalc ? 'Close PhaseWorks' : isREA ? 'Close Analysis' : mode === 'armory' ? 'Close Armory' : mode === 'whiteboard' ? 'Close Whiteboard' : 'Close Workspace';
    exit.addEventListener('click', (event) => {
      event.preventDefault();
      if (mode === 'workshop') closeBiggyWorkshop();
      else if (mode === 'whiteboard' && biggyPlannerWhiteboardDock) closeBiggyPlannerWhiteboard();
      else closeBiggyPlannerWorkspace();
    });
    const controls = document.createElement('div');
    controls.style.cssText = 'display:flex;align-items:center;gap:8px;flex-wrap:wrap';
    controls.append(exit);
    bar.append(title, controls);

    if (isUglys) {
      const frame = document.createElement('iframe');
      frame.title = 'Ugly’s reference lookup';
      frame.setAttribute('data-testid', 'biggy-uglys-reference-frame');
      frame.referrerPolicy = 'same-origin';
      frame.src = '/api/biggy/uglys/lookup';
      panel.__referenceTrigger = document.activeElement;
      const rail = document.querySelector('.biggy-top-rail-group');
      if (rail && typeof ResizeObserver === 'function') {
        panel.__referenceRailObserver = new ResizeObserver(() => {
          if (biggyPlannerWorkspacePanel === panel) positionBiggyPlannerWorkspace();
        });
        panel.__referenceRailObserver.observe(rail, {box:'border-box'});
      }
      panel.append(bar, frame);
      document.body.append(panel);
      return {panel, frame, exit};
    }

    if (mode === 'workshop') {
      panel.setAttribute('role','region');panel.removeAttribute('aria-modal');panel.setAttribute('aria-label','3D Workshop');
      panel.setAttribute('data-testid','biggy-workshop-pane');title.textContent='3D Workshop';exit.textContent='Close Workshop';exit.setAttribute('aria-label','Close Workshop');
      const frame=document.createElement('div');frame.className='biggy-workshop-content';panel.append(bar,frame);document.body.append(panel);
      panel.__biggyWorkshop=window.BiggyWorkshop.mount(frame,{sessionId:currentOriginalToolsSessionId,profileId:()=>typeof S==='undefined'?'':S.activeProfile||S.session?.profile||'',subscribeSessionChange:window.biggyToolArmorySubscribeSessionChange});
      return {panel,frame,exit};
    }
    if (isPhotometrics) {
      const frame = document.createElement('div');
      frame.className = 'biggy-photometrics-content';
      panel.__photometricsTrigger = document.activeElement;
      panel.append(bar, frame);
      document.body.append(panel);
      try {
        panel.__biggyPhotometrics = window.BiggyPhotometrics.mount(frame, {
          mode: mode === 'photometrics-studio' ? 'studio' : 'quick',
          sessionId: currentOriginalToolsSessionId,
          ownerId: () => photometricsOwnerScope,
          profileId: () => typeof S === 'undefined' ? '' : S.activeProfile || S.session?.profile || '',
          storage: photometricsStorage,
          subscribeSessionChange: window.biggyToolArmorySubscribeSessionChange,
          openStudio: () => { const trigger = panel.__photometricsTrigger; openBiggyCentralSurface('photometrics-studio'); if (biggyPlannerWorkspacePanel) biggyPlannerWorkspacePanel.__photometricsTrigger = trigger; },
        });
      } catch (error) { panel.remove(); throw error; }
      return { panel, frame, exit };
    }

    if (isBiggyCalc) {
      const frame = document.createElement('div');
      frame.className = 'biggycalc-content';
      panel.__calcTrigger = document.activeElement;
      panel.append(bar, frame);
      document.body.append(panel);
      try {
        panel.__biggyCalc = window.BiggyCalc.mount(frame, {
          sessionId: currentOriginalToolsSessionId,
          ownerId: () => biggyCalcOwnerScope,
          storage: biggyCalcStorage,
          subscribeSessionChange: window.biggyToolArmorySubscribeSessionChange,
        });
      } catch (error) { panel.remove(); throw error; }
      return {panel, frame, exit};
    }
    if (isREA) {
      const frame = document.createElement('div');
      frame.className = 'biggy-module-content';
      panel.__reaTrigger = document.activeElement;
      panel.append(bar, frame);
      document.body.append(panel);
      const module = isReaWorkspace ? window.BiggyREAWorkspace : isSoftware ? window.BiggyREASoftware : window.BiggyREAWebsite;
      panel.__biggyREA = module.mount(frame, {
        api: (path, options) => api(path, options), sessionId: currentOriginalToolsSessionId,
        profileId: () => typeof S === 'undefined' ? '' : S.activeProfile || S.session?.profile || '',
        openWebsite: () => openBiggyReaWebsite(), openSoftware: () => openBiggyReaSoftware(),
        subscribeSessionChange: window.biggyToolArmorySubscribeSessionChange,
      });
      return {panel, frame, exit};
    }
    if (mode === 'armory') {
      const frame = document.createElement('div');
      frame.className = 'biggy-armory-content';
      panel.__armoryTrigger = document.activeElement;
      panel.append(bar, frame);
      document.body.append(panel);
      panel.__biggyArmory = window.BiggyArmory.mount(frame, { api: window.api });
      return {panel, frame, exit};
    }

    const frame = document.createElement('iframe');
    frame.title = mode === 'whiteboard' ? 'Whiteboard' : 'Biggy Workspace';
    frame.setAttribute('data-testid', mode === 'whiteboard'
      ? 'biggy-visual-whiteboard-frame'
      : 'biggy-planner-workspace-frame');
    // Workspace: same-origin authenticated proxy. Whiteboard: local board editor.
    // Never put credentials or tokens in the URL.
    frame.addEventListener('load', () => { if (mode === 'workspace') {
      if(personalWorkspaceLease?.frame===frame&&!personalWorkspaceLease.doc&&workspaceOpeningLease?.frame===frame&&workspaceOpeningLease.until>Date.now()&&personalWorkspaceLease.sid===currentOriginalToolsSessionId()){
        try{if(frame.contentWindow.location.origin===location.origin&&frame.contentWindow.location.pathname===BIGGY_WORKSPACE_URL)personalWorkspaceLease.doc=frame.contentDocument;}catch(_){}
      }
      bindBiggyParentWhiteboard(frame); bindBiggyParentBrief(frame); bindBiggyParentHealth(frame); window.biggyWorkspaceBindRecovery?.(frame); window.biggyWorkspaceReconcileOnOpen?.(); } });
    frame.src = mode === 'whiteboard' ? BIGGY_VISUAL_WHITEBOARD_URL : BIGGY_WORKSPACE_URL;
    panel.append(bar, frame);
    if (mode === 'whiteboard') {
      biggyWhiteboardSession = {panel, landing:frame, exit};
    }
    document.body.append(panel);
    return {panel, frame, exit};
  }

  function openBiggyPlannerWorkspace({origin='owner'}={}) {
    if(origin==='owner')personalWorkspaceLease=null;
    openBiggyCentralSurface('workspace');
  }

  function openBiggyVisualWhiteboard() {
    openBiggyCentralSurface('whiteboard');
  }

  function installBiggyPlannerWorkspaceLifecycle() {
    if (biggyPlannerWorkspaceBound) return;
    biggyPlannerWorkspaceBound = true;
    window.addEventListener('resize', () => {
      if (biggyPlannerWorkspacePanel) positionBiggyPlannerWorkspace();
      positionBiggyPlannerWhiteboard();
    });
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !biggyPlannerWorkspacePanel) return;
      event.preventDefault();
      if (biggyWorkshopDock) closeBiggyWorkshop();
      else if (biggyPlannerHealth?.isOpen) biggyPlannerHealth.close();
      else if (biggyPlannerBriefFrame) closeBiggyPlannerBrief();
      else if (biggyPlannerWhiteboardDock) closeBiggyPlannerWhiteboard();
      else closeBiggyPlannerWorkspace();
    });
    window.addEventListener('popstate', () => {
      if (biggyPlannerBriefFrame && history.state?.biggyPlannerBrief !== biggyPlannerBriefMarker) {
        closeBiggyPlannerBrief({fromHistory: true});
      }
    });
    window.addEventListener('pagehide', () => {
      closeBiggyPlannerWorkspace({ restorePlanner: false, restoreFocus: false });
    }, { once: true });
    window.addEventListener('message', (event) => {
      if (event.origin !== location.origin) return;
      const data = event.data;
      if (!data || typeof data !== 'object') return;
      if (data.type === 'biggy.workshop.open.v1' && Object.keys(data).length===1) { openBiggyWorkshop(event).catch(()=>{}); return; }
      const session = biggyWhiteboardSession;
      if (data.type === 'argus-close-whiteboard') {
        if (session && (biggyPlannerWhiteboardDock || biggyPlannerWorkspacePanel === session.panel) && event.source === session.landing?.contentWindow) {
          if (biggyPlannerWhiteboardDock) closeBiggyPlannerWhiteboard();
          else closeBiggyPlannerWorkspace();
        }
        return;
      }
      if (data.type !== 'argus-open-visual-whiteboard') return;
      openBiggyVisualWhiteboard();
    });
  }

  function suppressBiggyStartupAsyncPanels() {
    try {
      if (typeof window.__biggyLiveDialogue?.hideForCleanHome === 'function') {
        window.__biggyLiveDialogue.hideForCleanHome();
      } else if (typeof window.__biggyLiveDialogue?.setVisible === 'function') {
        window.__biggyLiveDialogue.setVisible(false, { cleanHome: true });
      }
    } catch (_) { /* ignore */ }
    try {
      document.getElementById('biggyLiveDialog')?.remove();
      document.querySelector('#mainChat.biggy-live-dialog-open')?.classList.remove('biggy-live-dialog-open');
    } catch (_) { /* ignore */ }
    try {
      if (typeof window.__biggyRoundTrip?.hideForCleanHome === 'function') {
        window.__biggyRoundTrip.hideForCleanHome();
      } else if (typeof window.__biggyRoundTrip?.setVisible === 'function') {
        window.__biggyRoundTrip.setVisible(false, { cleanHome: true });
      } else {
        const monitor = document.getElementById('biggyCoreMonitor');
        if (monitor) monitor.hidden = true;
      }
    } catch (_) { /* ignore */ }
  }

  function closeBiggyOverlayDialogs() {
    try {
      if (window.ArgusNowcoastMap && typeof window.ArgusNowcoastMap.close === 'function') {
        window.ArgusNowcoastMap.close();
      }
    } catch (_) { /* ignore */ }
    try {
      if (window.ArgusMyradarDialog && typeof window.ArgusMyradarDialog.close === 'function') {
        window.ArgusMyradarDialog.close();
      }
    } catch (_) { /* ignore */ }
  }

  function clearBiggyTravelDockChrome() {
    const dlg = document.getElementById('biggyTravelMapDialog');
    if (dlg) {
      if (typeof dlg.__biggySetCollapsed === 'function') dlg.__biggySetCollapsed(true);
      else dlg.classList.add('is-collapsed');
      dlg.removeAttribute('data-rec-category');
      dlg.removeAttribute('data-active-category');
      dlg.classList.remove('has-lodging');
      const cards = dlg.querySelector('#biggyTravelLodgingCards');
      const rec = dlg.querySelector('#biggyTravelLodging');
      const actions = dlg.querySelector('#biggyTravelMapActions');
      const note = dlg.querySelector('#biggyTravelMapNote');
      const empty = dlg.querySelector('#biggyTravelEmptyCat');
      if (cards) cards.innerHTML = '';
      if (rec) {
        rec.hidden = true;
        rec.removeAttribute('data-rec-category');
        rec.setAttribute('data-has-cards', '0');
      }
      if (actions) {
        actions.innerHTML = '';
        actions.removeAttribute('data-action-category');
      }
      if (note) note.textContent = '';
      if (empty) empty.hidden = true;
      dlg.querySelectorAll('.biggy-category-rail-btn').forEach((button) => {
        button.classList.remove('is-active');
        button.setAttribute('aria-pressed', 'false');
      });
    }
    Object.keys(recommendationModelsByCategory).forEach((key) => {
      delete recommendationModelsByCategory[key];
    });
    lastMapModelKey = '';
    releaseTravelMap();
  }

  function clearBiggyVisualSurfaces() {
    clearRagTrace();
    document.getElementById('biggyRetrievedDocument')?.remove();
    markGalaxyFilterSelection('', 0);
    closeBiggyPlannerWorkspace({ restorePlanner: false, restoreFocus: false });
    closeBiggyVisionSurface({ restoreFocus: false });
    closeBiggyFleetDesktop();            // VULCAN may stay (unsaved design); the other surfaces still clear
    document.querySelector('#biggyMediaDialog .biggy-vision-close-surface')?.click();
    closeBiggyOverlayDialogs();
    setArgusRagPanelVisible(false, document.getElementById('biggyCockpitRag'), false);
    invalidateTravelVisuals();
    clearBiggyTravelDockChrome();
  }

  function presentBiggyCleanHomeVisuals(options = {}) {
    const markHomeDismissed = options.markHomeDismissed !== false;
    if (options.lockHistoricalHydration) window.__biggyBootHydrationPhase = true;
    const sid = currentHermesSessionId();
    if (markHomeDismissed && sid) {
      homeDismissedSession = sid;
      homeDismissedAt = Date.now() / 1000;
      window.dispatchEvent(new CustomEvent('biggy:clean-home'));
    }
    clearBiggyVisualSurfaces();
    suppressBiggyStartupAsyncPanels();
    dismissedTravelCorrelation = '';
    documentProgressSignature = '';
    const conversationLane = document.getElementById('biggyArgusConversationLane');
    if (conversationLane) {
      conversationLane.dataset.homeHidden = '1';
      conversationLane.hidden = true;
      delete conversationLane.dataset.historyView;
      syncNativeTranscriptPresentation(conversationLane);
    }
    if (!options.preserveCompletionTranscript) {
      completionMessages = [];
      completionMessagesSessionId = sid || '';
    }
    renderArgusConversationLane();
  }

  window.__biggyPresentCleanHomeAtBoot = (opts) => {
    presentBiggyCleanHomeVisuals({
      markHomeDismissed: true,
      lockHistoricalHydration: true,
      preserveCompletionTranscript: false,
      ...(opts && typeof opts === 'object' ? opts : {}),
    });
  };

  function resetBiggyWorkspace() {
    presentBiggyCleanHomeVisuals({
      markHomeDismissed: true,
      lockHistoricalHydration: false,
      preserveCompletionTranscript: true,
    });
  }

  async function startFreshBiggyWorkspace(selectionIntent = null) {
    const previousSid = currentHermesSessionId();
    await newSession(false, { worktree: false, cancelPrevious: true, selectionIntent });
    const sid = currentHermesSessionId();
    if (!sid || sid === previousSid) throw new Error('Fresh conversation was not created');
    completionMessages = [];
    completionMessagesSessionId = sid;
    activeSessionReconcileSignature = '';
    serverTurnSession = sid;
    serverTurnFloor = Date.now() / 1000;
    documentProgressSignature = '';
    setArgusRagPanelVisible(false, document.getElementById('biggyCockpitRag'), false);
    const composer = document.getElementById('msg');
    if (composer) composer.value = '';
    if (typeof S !== 'undefined') S.pendingFiles = [];
    if (typeof renderTray === 'function') renderTray();
    window.__biggyRoundTrip?.seal?.(previousSid);
    window.__biggyRoundTrip?.view(sid, []);
    renderArgusConversationLane();
    return sid;
  }

  function makeHomeControl() {
    const home = el('button', 'biggy-fleet-machine biggy-fleet-home is-online');
    home.type = 'button';
    home.dataset.machine = 'HOME';
    home.title = 'Start fresh and clear all dialogs';
    home.setAttribute('aria-label', home.title);
    home.innerHTML = '<span class="biggy-fleet-state" aria-hidden="true"></span><span>HOME</span>';
    home.addEventListener('click', (event) => {
      home.__biggyHomeRun = (async () => {
      event.preventDefault();
      if (home.disabled) return;
      home.disabled = true;
      const selectionIntent = !document.hidden
        ? window.__biggyCreateSelectionIntent?.(event, {kind:'new-conversation'}) || null : null;
      const previousSid = currentHermesSessionId();
      window.closePhantomPane?.();
      resetBiggyWorkspace();
      try {
        const sid = await startFreshBiggyWorkspace(selectionIntent);
        return {ok: true, previousSid, sid};
      } catch (error) {
        console.error('[biggy] Home reset failed', error);
        if (typeof showToast === 'function') showToast('Home could not start a fresh conversation. Please retry.', 5000);
      } finally {
        home.disabled = false;
      }
      })();
    });
    home.dataset.railLocalReady = "true";
    return home;
  }

  function makeSpeechSyncControl() {
    const sync = el('span', 'biggy-fleet-sync-wrap');
    sync.innerHTML =
      '<button id="argusSpeechSyncToggle" class="biggy-fleet-machine biggy-fleet-sync is-online" type="button" '
      + 'aria-expanded="false" aria-controls="argusSpeechSyncPanel" title="Tune A.R.G.U.S. speech pulse timing">'
      + '<span class="biggy-fleet-state" aria-hidden="true"></span><span>SYNC</span></button>'
      + '<div id="argusSpeechSyncPanel" class="biggy-argus-sync-panel" hidden>'
      + '<label>GAIN <input id="argusSpeechSyncGain" type="range" min="0.5" max="2" step="0.05">'
      + '<output id="argusSpeechSyncGainOut">100%</output></label>'
      + '<label>LEAD <input id="argusSpeechSyncLead" type="range" min="-250" max="300" step="10">'
      + '<output id="argusSpeechSyncLeadOut">+80 ms</output></label></div>';
    installArgusSpeechSyncTuner(sync);
    sync.querySelector("button").dataset.railLocalReady = "true";
    return sync;
  }

  function recordRailEvidence(button, available, reason, checkedAt = Date.now(), receipt = null) {
    if (!button) return;
    let previous;
    try { previous = JSON.parse(button.dataset.railEvidence || 'null'); } catch (_) { previous = null; }
    if (previous && Number.isFinite(previous.checkedAt) && checkedAt < previous.checkedAt) return;
    button.dataset.railEvidence = JSON.stringify({ available: available === null ? null : !!available, reason, checkedAt, ...(receipt || {}) });
  }

  function setCockpitAvailability(button, available) {
    if (!button) return;
    button.classList.toggle('is-online', !!available);
    button.classList.toggle('is-offline', !available);
    // Availability must never set selection chrome (ok / aria-pressed / border).
    button.classList.remove('ok', 'down', 'muted');
  }

  async function refreshCockpitServiceAvailability() {
    if (document.hidden) return;
    const observedAt = Date.now();
    const rag = document.getElementById('biggyCockpitRag');
    if (rag) {
      try {
        const response = await fetch(`${ARGUS_RAG_INGEST_PROXY}/health`, {
          credentials: 'same-origin',
          cache: 'no-store',
        });
        let available = false;
        if (response.ok) {
          try {
            const payload = await response.json();
            if (payload && typeof payload === 'object') {
              available = payload.api_alive === true || payload.ok === true || /^(ok|healthy|ready|online)$/i.test(String(payload.status || ''));
              if (payload.api_alive === false || payload.ok === false) available = false;
              else if (payload.status && /^(down|error|offline)$/i.test(String(payload.status))) {
                available = false;
              }
            }
          } catch (_err) {
            // A malformed body cannot establish usable RAG service availability.
          }
        }
        setCockpitAvailability(rag, available);
        recordRailEvidence(rag, available, available ? 'Existing RAG ingest health check responded successfully; corpus freshness and query quality are not tested.' : 'Existing RAG ingest health check failed.', observedAt);
      } catch (_err) {
        setCockpitAvailability(rag, false);
        recordRailEvidence(rag, false, 'Existing RAG ingest health request failed.', observedAt);
      }
    }
    const vision = document.getElementById('biggyVision');
    if (vision) {
      // Native ARGUS Vision surface is host-local and always mountable here.
      setCockpitAvailability(vision, true);
      vision.dataset.railLocalReady = String(!!document.getElementById('biggyVisionMenu'));
    }
  }

  function installCockpitServiceAvailabilityPolling() {
    refreshCockpitServiceAvailability().catch(() => {});
    if (cockpitServiceAvailTimer) window.clearInterval(cockpitServiceAvailTimer);
    cockpitServiceAvailTimer = window.setInterval(() => {
      refreshCockpitServiceAvailability().catch(() => {});
    }, 15000);
  }

  function syncVisionToggleSelection() {
    const toggle = document.getElementById('biggyVision');
    if (!toggle) return;
    const menu = document.getElementById('biggyVisionMenu');
    const menuOpen = !!(menu && !menu.hidden);
    const surfaceOpen = !!biggyVisionSurfacePanel;
    toggle.setAttribute('aria-expanded', menuOpen ? 'true' : 'false');
    toggle.setAttribute('aria-pressed', surfaceOpen ? 'true' : 'false');
  }

  function positionBiggyVisionSurface() {
    const panel = biggyVisionSurfacePanel;
    if (!panel) return;
    const rail = document.querySelector('.biggy-top-rail-group');
    // Lower bound from Orb geometry — never the message composer — so the Orb
    // stays visible and interactive beneath a clear gap.
    const orb = document.getElementById('biggyArgusReactor')
      || document.getElementById('j-orb');
    const top = Math.max(76, Math.round((rail?.getBoundingClientRect().bottom || 64) + 12));
    const orbGap = 16;
    let bottom = 220;
    if (orb) {
      const orbTop = orb.getBoundingClientRect().top;
      bottom = Math.max(96, Math.round(window.innerHeight - orbTop + orbGap));
    }
    // Centered tool-panel under the cockpit rail — never full-bleed left/right.
    const gutter = window.innerWidth <= 760 ? 12 : 48;
    const maxPanelWidth = 920;
    const width = Math.max(
      280,
      Math.min(maxPanelWidth, window.innerWidth - (gutter * 2)),
    );
    panel.style.top = `${top}px`;
    panel.style.bottom = `${bottom}px`;
    panel.style.left = '50%';
    panel.style.right = 'auto';
    panel.style.width = `${width}px`;
    panel.style.maxWidth = `calc(100vw - ${gutter * 2}px)`;
    panel.style.transform = 'translateX(-50%)';
    // Keep panel from collapsing when vertical room is tight; body scrolls.
    const available = Math.max(120, window.innerHeight - top - bottom);
    panel.style.maxHeight = `${available}px`;
  }


  function ownerVisionCapabilityCopy(capability) {
    const cap = capability && typeof capability === 'object' ? capability : {};
    const support = String(cap.image_support || '');
    if (support === 'local_verified' || cap.verified === true) {
      return Object.freeze({
        state: 'available',
        detail: 'Local analysis is configured and working. Capture starts only when you choose Capture or Intake.',
      });
    }
    if (support === 'configured_unverified') {
      return Object.freeze({
        state: 'available',
        detail: 'Local analysis is configured but not yet tested. Capture starts only when you choose Capture or Intake.',
      });
    }
    if (support === 'configured_failed') {
      return Object.freeze({
        state: 'unavailable',
        detail: 'Local analysis is unavailable right now. You can still intake and save an original when a task is selected.',
      });
    }
    if (support === 'unconfigured') {
      return Object.freeze({
        state: 'unavailable',
        detail: 'Local analysis is not configured. Capture and save still work when a task is selected.',
      });
    }
    return Object.freeze({
      state: 'available',
      detail: 'Visual capture is ready. Capture starts only when you choose Capture or Intake.',
    });
  }

  function refreshBiggyVisionCapability(force) {
    if (!force && biggyVisionLiveCapability) {
      return Promise.resolve(biggyVisionLiveCapability);
    }
    if (!force && biggyVisionCapabilityFetch) return biggyVisionCapabilityFetch;
    biggyVisionCapabilityFetch = fetch('/biggy-workspace/api/v1/vision/capability', {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((payload) => {
        const cap = payload && payload.capability ? payload.capability : null;
        biggyVisionLiveCapability = cap;
        return cap;
      })
      .catch(() => {
        biggyVisionLiveCapability = null;
        return null;
      })
      .finally(() => {
        biggyVisionCapabilityFetch = null;
      });
    return biggyVisionCapabilityFetch;
  }

  function signalBiggyVisionCaptureRelease() {
    const frame = biggyVisionCaptureFrame
      || document.querySelector('[data-testid="biggy-vision-capture-frame"]');
    if (!frame) return;
    try {
      frame.contentWindow?.postMessage(
        { type: 'argus-vision-release-capture' },
        location.origin,
      );
    } catch (_err) { /* ignore */ }
  }

  function releaseBiggyVisionCaptureMedia() {
    const frame = biggyVisionCaptureFrame
      || document.querySelector('[data-testid="biggy-vision-capture-frame"]');
    biggyVisionCaptureFrame = null;
    if (!frame) return;
    signalBiggyVisionCaptureRelease();
    try { frame.src = 'about:blank'; } catch (_err) { /* ignore */ }
    try { frame.remove(); } catch (_err) { /* ignore */ }
  }

  function ensureBiggyTdCameraOverlayModule() {
    if (window.BiggyTdCameraOverlay) return Promise.resolve(window.BiggyTdCameraOverlay);
    return new Promise((resolve, reject) => {
      const existing = document.querySelector('script[data-biggy-td-camera-overlay]');
      if (existing) {
        existing.addEventListener('load', () => resolve(window.BiggyTdCameraOverlay));
        existing.addEventListener('error', () => reject(new Error('td_camera_overlay_failed')));
        return;
      }
      const s = document.createElement('script');
      s.src = '/static/td-camera/viewer-overlay.js?v=egs-bg-20260921c';
      s.dataset.biggyTdCameraOverlay = '1';
      s.onload = () => resolve(window.BiggyTdCameraOverlay);
      s.onerror = () => reject(new Error('td_camera_overlay_failed'));
      document.head.appendChild(s);
    });
  }

  function openBiggyTdCameraOverlay(admitted = () => true) {
    // Independent of Vision surface / Workspace — settings on demand; feed is separate.
    ensureBiggyTdCameraOverlayModule()
      .then((api) => {
        if (!admitted()) return;
        if (api && typeof api.openSettings === 'function') api.openSettings();
        else if (api && typeof api.open === 'function') api.open();
        syncVisionActivityChrome();
      })
      .catch(() => { /* fail closed; Start path reports errors inside settings */ });
  }

  function ensureBiggyPresentationModule() {
    if (window.BiggyPresentation) return Promise.resolve(window.BiggyPresentation);
    return new Promise((resolve, reject) => {
      const existing = document.querySelector('script[data-biggy-presentation]');
      if (existing) {
        existing.addEventListener('load', () => resolve(window.BiggyPresentation));
        existing.addEventListener('error', () => reject(new Error('presentation_script_failed')));
        return;
      }
      const s = document.createElement('script');
      s.src = '/static/presentation/recorder.js';
      s.dataset.biggyPresentation = '1';
      s.onload = () => resolve(window.BiggyPresentation);
      s.onerror = () => reject(new Error('presentation_script_failed'));
      document.head.appendChild(s);
    });
  }

  function openBiggyPresentationPanel(admitted = () => true) {
    // Opening settings does not capture — On starts recording only.
    ensureBiggyPresentationModule()
      .then((api) => {
        if (!admitted()) return;
        if (api && typeof api.open === 'function') api.open();
        syncVisionActivityChrome();
      })
      .catch(() => {});
  }

  function ensureBiggyGesturesModule() {
    if (window.BiggyGestures) return Promise.resolve(window.BiggyGestures);
    return import('/static/td-camera/gestures/gestures-panel.js')
      .then((mod) => {
        const api = window.BiggyGestures || (mod && (mod.default || mod));
        if (!api) throw new Error('gestures_module_missing');
        window.BiggyGestures = api;
        return api;
      });
  }

  function mountBiggyGesturesPanel(host) {
    if (!host) return;
    ensureBiggyGesturesModule()
      .then((api) => {
        if (!biggyVisionSurfacePanel || biggyVisionSurfaceActive !== 'gestures') return;
        if (api && typeof api.mount === 'function') api.mount(host);
      })
      .catch((err) => {
        host.innerHTML =
          '<p class="biggy-vision-idle-note" data-testid="biggy-vision-idle-note">'
          + 'Gestures module failed to load. Pointer and keyboard remain the controls.</p>'
          + `<pre data-testid="biggy-gestures-load-error">${String(err && err.message ? err.message : err)}</pre>`;
      });
  }

  function ensureBiggyFocusGuidanceModule() {
    if (window.BiggyVisionFocusGuidance) {
      return Promise.resolve(window.BiggyVisionFocusGuidance);
    }
    return new Promise((resolve, reject) => {
      const existing = document.querySelector('script[data-biggy-focus-guidance]');
      if (existing) {
        existing.addEventListener('load', () => resolve(window.BiggyVisionFocusGuidance));
        existing.addEventListener('error', () => reject(new Error('focus_guidance_script_failed')));
        return;
      }
      const s = document.createElement('script');
      s.src = '/static/vision/focus-guidance.js';
      s.dataset.biggyFocusGuidance = '1';
      s.onload = () => resolve(window.BiggyVisionFocusGuidance);
      s.onerror = () => reject(new Error('focus_guidance_script_failed'));
      document.head.appendChild(s);
    });
  }

  function mountBiggyFocusGuidancePanel(host) {
    if (!host) return;
    ensureBiggyFocusGuidanceModule()
      .then((api) => {
        if (!biggyVisionSurfacePanel) return;
        if (biggyVisionSurfaceActive !== 'focus' && biggyVisionSurfaceActive !== 'guidance') return;
        if (api && typeof api.mount === 'function') api.mount(host);
      })
      .catch((err) => {
        host.innerHTML =
          '<p class="biggy-vision-idle-note" data-testid="biggy-vision-idle-note">'
          + 'Focus / Guidance module failed to load.</p>'
          + `<pre>${String(err && err.message ? err.message : err)}</pre>`;
      });
  }

  function syncVisionActivityChrome() {
    const toggle = document.getElementById('biggyVision');
    const cam = window.BiggyTdCameraOverlay;
    const pres = window.BiggyPresentation;
    const previewing = !!(cam && typeof cam.isViewing === 'function' && cam.isViewing());
    const recording = !!(pres && typeof pres.isRecording === 'function' && pres.isRecording());
    const phase = pres && typeof pres.phase === 'function' ? String(pres.phase() || '') : '';
    const failed = phase === 'failed';
    const errMsg = (pres && typeof pres.lastStatus === 'function')
      ? String(pres.lastStatus() || '').trim()
      : '';
    const succinctErr = errMsg
      ? (errMsg.length > 90 ? `${errMsg.slice(0, 87)}…` : errMsg)
      : 'Presentation error — open VISION→Presentation';
    if (toggle) {
      toggle.classList.toggle('is-vision-live', previewing || recording);
      toggle.classList.toggle('is-presentation-recording', recording);
      toggle.classList.toggle('is-presentation-error', failed && !recording);
      if (failed && !recording) {
        toggle.title = succinctErr;
      } else if (recording) {
        toggle.title = 'Presentation recording — open VISION→Presentation for Off / Open saved';
      } else if (previewing) {
        toggle.title = 'Camera feed live — open VISION→Camera for settings / Stop';
      } else {
        toggle.title = 'Open ARGUS Vision control panels';
      }
    }
    const camItem = document.querySelector('[data-testid="biggy-vision-camera"]');
    if (camItem) {
      camItem.textContent = previewing ? 'Camera (live…)' : 'Camera';
      camItem.classList.toggle('is-live-activity', previewing);
    }
    const presItem = document.querySelector('[data-testid="biggy-vision-presentation"]');
    if (presItem) {
      if (recording) {
        presItem.textContent = phase === 'finalizing' ? 'Presentation (saving…)' : 'Presentation (recording…)';
        presItem.classList.add('is-recording-activity');
        presItem.classList.remove('is-error-activity');
      } else if (failed) {
        presItem.textContent = 'Presentation (error…)';
        presItem.classList.remove('is-recording-activity');
        presItem.classList.add('is-error-activity');
      } else {
        presItem.textContent = 'Presentation';
        presItem.classList.remove('is-recording-activity');
        presItem.classList.remove('is-error-activity');
      }
    }
    // Keep Overview honest when Camera / Presentation phase changes while open.
    if (biggyVisionSurfacePanel && biggyVisionSurfaceActive === 'overview') {
      const list = biggyVisionSurfacePanel.querySelector('[data-testid="biggy-vision-overview-list"]');
      if (list) {
        const overviewEntries = [
          ...BIGGY_VISION_PANELS.slice(0, 2),
          BIGGY_VISION_CAMERA_ENTRY,
          BIGGY_VISION_PRESENTATION_ENTRY,
          ...BIGGY_VISION_PANELS.slice(2),
        ];
        list.innerHTML = overviewEntries.map((item) => {
          const row = visionSenseFor(item.panel);
          return `<li data-testid="biggy-vision-overview-${item.panel}">`
            + `<b>${item.label}</b>`
            + `<span class="biggy-vision-sense-state">${row.state}</span>`
            + `<small>${row.detail}</small></li>`;
        }).join('') + visionNetworkCameraRow();
      }
    }
  }
  window.__biggySyncVisionActivity = syncVisionActivityChrome;
  window.openBiggyVisionSurface = openBiggyVisionSurface;

  function visionSenseFor(panelId) {
    const id = String(panelId || '').trim();
    if (id === 'gestures' && window.BiggyGestures && typeof window.BiggyGestures.readiness === 'function') {
      try {
        const g = window.BiggyGestures.readiness();
        if (g && g.gesturesEnabled) {
          return Object.freeze({
            state: 'on',
            detail: g.realHandDetected
              ? `Hand seen (${g.lastObservation && g.lastObservation.primaryPose
                ? g.lastObservation.primaryPose
                : 'hand'}). Observation only — nothing is clicked or typed.`
              : 'Gestures on. Show your hand in the Camera feed. Observation only.',
          });
        }
      } catch (_err) { /* fall through */ }
    }
    if (id === 'vision' || id === 'overview') {
      const live = ownerVisionCapabilityCopy(biggyVisionLiveCapability);
      if (id === 'vision') return live;
      return Object.freeze({
        state: live.state,
        detail: live.detail,
      });
    }
    if (id === 'camera') {
      const cam = window.BiggyTdCameraOverlay;
      const viewing = !!(cam && typeof cam.isViewing === 'function' && cam.isViewing());
      return Object.freeze({
        state: viewing ? 'on' : 'off',
        detail: viewing
          ? 'Camera feed is live (image-only lower-left).'
          : 'Camera feed is off. Open VISION→Camera to start.',
      });
    }
    if (id === 'presentation') {
      const pres = window.BiggyPresentation;
      const phase = pres && typeof pres.phase === 'function' ? String(pres.phase() || '') : 'idle';
      if (pres && typeof pres.isRecording === 'function' && pres.isRecording()) {
        return Object.freeze({
          state: 'on',
          detail: phase === 'finalizing'
            ? 'Presentation is saving the recording.'
            : 'Presentation is recording the selected GUI.',
        });
      }
      if (phase === 'failed') {
        return Object.freeze({
          state: 'unavailable',
          detail: (pres.lastStatus && pres.lastStatus()) || 'Presentation error — reopen settings.',
        });
      }
      if (phase === 'saved') {
        return Object.freeze({
          state: 'available',
          detail: 'Last presentation saved. Open VISION→Presentation for playback.',
        });
      }
      return Object.freeze({
        state: 'off',
        detail: 'Presentation recording is off (mic stays off until you enable it).',
      });
    }
    if (id === 'focus') {
      return Object.freeze({
        state: biggyVisionSurfaceActive === 'focus' ? 'available' : 'off',
        detail: biggyVisionSurfaceActive === 'focus'
          ? 'Focus panel is open — capture or intake an image; crop optional.'
          : 'Focus is idle. Open Focus to capture a window/tab or intake an image.',
      });
    }
    if (id === 'guidance') {
      return Object.freeze({
        state: (biggyVisionSurfaceActive === 'guidance' || biggyVisionSurfaceActive === 'focus')
          ? 'available'
          : 'off',
        detail: 'Screen Guidance asks the local vision model about the Focus image. It never clicks or types.',
      });
    }
    return ARGUS_VISION_SENSE_STATES[id] || Object.freeze({
      state: 'unavailable',
      detail: 'Unknown vision function.',
    });
  }

  function renderBiggyVisionSurfaceBody(panel, activeId) {
    const body = panel.querySelector('[data-testid="biggy-vision-surface-body"]');
    const selector = panel.querySelector('[data-testid="biggy-vision-function-selector"]');
    if (!body || !selector) return;
    const previous = biggyVisionSurfaceActive;
    const active = BIGGY_VISION_PANEL_IDS.includes(activeId) ? activeId : 'overview';
    if (previous === 'vision' && active !== 'vision') {
      releaseBiggyVisionCaptureMedia();
    }
    biggyVisionSurfaceActive = active;
    selector.querySelectorAll('[data-vision-panel]').forEach((node) => {
      const selected = node.getAttribute('data-vision-panel') === active;
      node.classList.toggle('is-selected', selected);
      node.setAttribute('aria-pressed', selected ? 'true' : 'false');
    });
    const entry = BIGGY_VISION_PANELS.find((item) => item.panel === active) || BIGGY_VISION_PANELS[0];
    const sense = visionSenseFor(active);
    const stateClass = /^(available|on)$/i.test(sense.state)
      ? 'is-available'
      : (/^(off)$/i.test(sense.state) ? 'is-off' : 'is-unavailable');
    const overviewEntries = [
      ...BIGGY_VISION_PANELS.slice(0, 2),
      BIGGY_VISION_CAMERA_ENTRY,
      BIGGY_VISION_PRESENTATION_ENTRY,
      ...BIGGY_VISION_PANELS.slice(2),
    ];
    const overviewRows = overviewEntries.map((item) => {
      const row = visionSenseFor(item.panel);
      return `<li data-testid="biggy-vision-overview-${item.panel}">`
        + `<b>${item.label}</b>`
        + `<span class="biggy-vision-sense-state">${row.state}</span>`
        + `<small>${row.detail}</small></li>`;
    }).join('') + visionNetworkCameraRow();

    let mainHtml = '';
    if (active === 'overview') {
      mainHtml = `<ul class="biggy-vision-overview-list" data-testid="biggy-vision-overview-list">${overviewRows}</ul>`;
    } else if (active === 'vision') {
      mainHtml =
        `<div class="biggy-vision-capture-host" data-testid="biggy-vision-capture-host">`
        + `<iframe class="biggy-vision-capture-frame" data-testid="biggy-vision-capture-frame" `
        + `title="Visual capture" referrerpolicy="same-origin" `
        + `allow="display-capture" `
        + `src="${BIGGY_VISION_CAPTURE_URL}"></iframe>`
        + `</div>`;
    } else if (active === 'gestures') {
      mainHtml =
        `<div class="biggy-gestures-host" data-testid="biggy-gestures-host">`
        + `<p class="biggy-vision-idle-note">Loading gestures…</p>`
        + `</div>`;
    } else if (active === 'focus' || active === 'guidance') {
      mainHtml =
        `<div class="biggy-focus-host" data-testid="biggy-focus-host">`
        + `<p class="biggy-vision-idle-note">Loading Focus / Guidance…</p>`
        + `</div>`;
    } else if (active === 'control') {
      mainHtml =
        `<p class="biggy-vision-idle-note" data-testid="biggy-vision-idle-note">`
        + `${entry.label} stays disabled in this release. No automatic action runs from here.</p>`;
    } else {
      mainHtml =
        `<p class="biggy-vision-idle-note" data-testid="biggy-vision-idle-note">`
        + `${entry.label} is idle. It never opens Planner or a new tab, and it performs no automatic action.</p>`;
    }

    if (previous === 'gestures' && active !== 'gestures') {
      try {
        if (window.BiggyGestures && typeof window.BiggyGestures.unmount === 'function') {
          window.BiggyGestures.unmount();
        }
      } catch (_err) { /* ignore */ }
    }
    if ((previous === 'focus' || previous === 'guidance')
        && active !== 'focus' && active !== 'guidance') {
      try {
        const api = window.BiggyVisionFocusGuidance;
        // Soft detach keeps Focus snapshot for return from Overview / sibling panels.
        if (api && typeof api.detach === 'function') api.detach();
        else if (api && typeof api.unmount === 'function') api.unmount();
      } catch (_err) { /* ignore */ }
    }

    body.innerHTML =
      `<header class="biggy-vision-panel-heading">`
      + `<h2 id="biggyVisionSurfaceTitle">${entry.label}</h2>`
      + `<p class="biggy-vision-sense-pill ${stateClass}" data-testid="biggy-vision-availability">`
      + `<span class="biggy-fleet-state" aria-hidden="true"></span>`
      + `<span>${sense.state}</span></p>`
      + `</header>`
      + `<p class="biggy-vision-sense-detail" data-testid="biggy-vision-detail">${sense.detail}</p>`
      + mainHtml;
    panel.setAttribute('aria-labelledby', 'biggyVisionSurfaceTitle');
    panel.dataset.activePanel = active;
    if (active === 'vision') {
      biggyVisionCaptureFrame = body.querySelector('[data-testid="biggy-vision-capture-frame"]');
    }
    if (active === 'gestures') {
      mountBiggyGesturesPanel(body.querySelector('[data-testid="biggy-gestures-host"]'));
    }
    if (active === 'focus' || active === 'guidance') {
      mountBiggyFocusGuidancePanel(body.querySelector('[data-testid="biggy-focus-host"]'));
    }
    if (active === 'overview') {
      // One catalog: fill the Network cameras row from the Network module.
      refreshBiggyVisionNetworkCameras().then(() => {
        if (!biggyVisionSurfacePanel || biggyVisionSurfaceActive !== 'overview') return;
        const row = panel.querySelector('[data-testid="biggy-vision-overview-network-cameras"]');
        if (row) row.outerHTML = visionNetworkCameraRow();
      });
    }
    // Refresh live capability into overview/vision copy without blocking first paint.
    refreshBiggyVisionCapability(false).then((cap) => {
      if (!biggyVisionSurfacePanel || biggyVisionSurfaceActive !== active) return;
      const next = visionSenseFor(active);
      const detail = panel.querySelector('[data-testid="biggy-vision-detail"]');
      const pill = panel.querySelector('[data-testid="biggy-vision-availability"] span:last-child');
      if (detail) detail.textContent = next.detail;
      if (pill) pill.textContent = next.state;
      const list = panel.querySelector('[data-testid="biggy-vision-overview-list"]');
      if (list && active === 'overview') {
        const overviewEntries = [
          ...BIGGY_VISION_PANELS.slice(0, 2),
          BIGGY_VISION_CAMERA_ENTRY,
          BIGGY_VISION_PRESENTATION_ENTRY,
          ...BIGGY_VISION_PANELS.slice(2),
        ];
        list.innerHTML = overviewEntries.map((item) => {
          const row = visionSenseFor(item.panel);
          return `<li data-testid="biggy-vision-overview-${item.panel}">`
            + `<b>${item.label}</b>`
            + `<span class="biggy-vision-sense-state">${row.state}</span>`
            + `<small>${row.detail}</small></li>`;
        }).join('') + visionNetworkCameraRow();
      }
      void cap;
    });
  }

  function closeBiggyVisionSurface({ restoreFocus = true } = {}) {
    const panel = biggyVisionSurfacePanel;
    if (biggyVisionSurfaceActive === 'gestures') {
      try {
        if (window.BiggyGestures && typeof window.BiggyGestures.unmount === 'function') {
          window.BiggyGestures.unmount();
        }
      } catch (_err) { /* ignore */ }
    }
    if (biggyVisionSurfaceActive === 'focus' || biggyVisionSurfaceActive === 'guidance') {
      try {
        if (window.BiggyVisionFocusGuidance && typeof window.BiggyVisionFocusGuidance.unmount === 'function') {
          window.BiggyVisionFocusGuidance.unmount();
        }
      } catch (_err) { /* ignore */ }
    }
    releaseBiggyVisionCaptureMedia();
    document.body.classList.remove(VISION_SURFACE_BODY_CLASS);
    if (panel && panel.parentNode) panel.remove();
    biggyVisionSurfacePanel = null;
    biggyVisionSurfaceActive = '';
    syncVisionToggleSelection();
    if (restoreFocus) {
      try { document.getElementById('biggyVision')?.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
    }
  }

  function openBiggyVisionSurface(panelId, admitted = () => true) {
    if (!admitted()) return;
    const id = String(panelId || '').trim();
    if (id === 'camera') {
      openBiggyTdCameraOverlay(admitted);
      return;
    }
    if (id === 'presentation') {
      openBiggyPresentationPanel(admitted);
      return;
    }
    if (!BIGGY_VISION_PANEL_IDS.includes(id)) return;
    // Hard guarantee: Vision choices never open Planner Workspace or external windows.
    if (biggyPlannerWorkspacePanel) {
      closeBiggyPlannerWorkspace({ restorePlanner: false, restoreFocus: false });
    }
    if (biggyVisionSurfacePanel) {
      renderBiggyVisionSurfaceBody(biggyVisionSurfacePanel, id);
      positionBiggyVisionSurface();
      syncVisionToggleSelection();
      const selected = biggyVisionSurfacePanel.querySelector(
        `[data-vision-panel="${id}"]`,
      );
      try { selected?.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
      return;
    }

    const panel = document.createElement('section');
    panel.id = 'biggyVisionSurface';
    panel.className = 'biggy-vision-surface';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-label', 'ARGUS Vision controls');
    panel.setAttribute('data-testid', 'biggy-vision-surface');

    const bar = document.createElement('div');
    bar.className = 'biggy-vision-surface-bar';
    const title = document.createElement('b');
    title.textContent = 'ARGUS Vision';
    const exit = document.createElement('button');
    exit.type = 'button';
    exit.id = 'biggyVisionCloseSurface';
    exit.className = 'biggy-vision-close-surface';
    exit.setAttribute('data-testid', 'biggy-vision-close-surface');
    exit.setAttribute('aria-label', 'Close Vision panel');
    exit.textContent = 'Close Vision';
    exit.addEventListener('click', (event) => {
      event.preventDefault();
      closeBiggyVisionSurface();
    });
    bar.append(title, exit);

    const selector = document.createElement('div');
    selector.className = 'biggy-vision-function-selector';
    selector.setAttribute('role', 'toolbar');
    selector.setAttribute('aria-label', 'Vision function selector');
    selector.setAttribute('data-testid', 'biggy-vision-function-selector');
    BIGGY_VISION_PANELS.forEach((entry) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'biggy-vision-function';
      button.setAttribute('data-vision-panel', entry.panel);
      button.setAttribute('data-testid', `biggy-vision-surface-${entry.panel}`);
      button.setAttribute('aria-pressed', 'false');
      button.textContent = entry.label;
      button.addEventListener('click', (event) => {
        event.preventDefault();
        renderBiggyVisionSurfaceBody(panel, entry.panel);
      });
      selector.appendChild(button);
    });

    const body = document.createElement('div');
    body.className = 'biggy-vision-surface-body';
    body.setAttribute('data-testid', 'biggy-vision-surface-body');
    panel.append(bar, selector, body);
    document.body.append(panel);
    document.body.classList.add(VISION_SURFACE_BODY_CLASS);
    biggyVisionSurfacePanel = panel;
    renderBiggyVisionSurfaceBody(panel, id);
    positionBiggyVisionSurface();
    syncVisionToggleSelection();
    installBiggyVisionSurfaceLifecycle();
    try { exit.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
  }

  // Audio follows the centered Vision pane contract, keeping the Orb available.
  function openBiggyAudioPane() {
    if (document.getElementById('biggyMediaDialog')) return;
    const panel = document.createElement('section');
    panel.id = 'biggyMediaDialog';
    panel.className = 'biggy-vision-surface';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'Audio');
    const bar = document.createElement('div');
    bar.className = 'biggy-vision-surface-bar';
    const title = document.createElement('b'); title.textContent = 'Audio';
    const close = document.createElement('button');
    close.type = 'button'; close.textContent = 'Close';
    close.className = 'biggy-vision-close-surface';
    close.setAttribute('aria-label', 'Close Audio');
    const nav = document.createElement('nav');
    nav.className = 'biggy-vision-function-selector';
    nav.setAttribute('aria-label', 'Audio views');
    const frame = document.createElement('iframe');
    frame.title = 'Receiver controls';
    let selected = 'receiver';
    let contentObserver;
    const select = (view) => {
      if (selected === 'youtube' && view !== 'youtube') {
        try { frame.contentDocument?.getElementById('youtube-unload')?.click(); }
        catch (_) { /* same-origin wrapper only */ }
      }
      selected = view;
      panel.dataset.audioView = view;
      nav.querySelectorAll('button').forEach(button => {
        button.setAttribute('aria-pressed', String(button.dataset.audioView === view));
      });
      const path = view === 'library' ? '/biggy-music/'
        : view === 'youtube' ? '/static/biggy-audio-youtube.html'
        : '/biggy-media/';
      frame.title = view === 'library' ? 'Navidrome music library'
        : view === 'youtube' ? 'YouTube player'
        : `${view === 'receiver' ? 'Receiver' : view === 'shields' ? 'SHIELD' : 'Speaker'} controls`;
      frame.allowFullscreen = view === 'youtube';
      frame.allow = view === 'youtube' ? 'fullscreen; picture-in-picture' : '';
      if (frame.getAttribute('src') !== path) frame.src = path;
      else frame.contentWindow?.postMessage({type: 'argus-audio-view', view}, location.origin);
      position();
    };
    for (const [view, label] of [['receiver', 'Receiver'], ['speakers', 'Speakers'], ['shields', 'SHIELD'], ['library', 'Library'], ['youtube', 'YouTube']]) {
      const button = document.createElement('button');
      button.type = 'button'; button.textContent = label;
      button.className = 'biggy-vision-function'; button.dataset.audioView = view;
      button.addEventListener('click', () => select(view)); nav.append(button);
    }
    const position = () => {
      const rail = document.querySelector('.biggy-top-rail-group');
      const orb = document.getElementById('biggyArgusReactor') || document.getElementById('j-orb');
      const top = Math.max(76, Math.round((rail?.getBoundingClientRect().bottom || 64) + 12));
      const bottom = selected === 'shields' ? 90 : orb ? Math.max(96, Math.round(innerHeight - orb.getBoundingClientRect().top + 16)) : 220;
      panel.style.top = `${top}px`;
      let preferred = 680;
      if (selected === 'receiver') {
        preferred = innerWidth <= 620 ? 720 : 480;
        try {
          const doc = frame.contentDocument;
          const content = doc?.querySelector('main');
          if (content && doc.body.dataset.view === 'receiver') {
            preferred = Math.ceil(content.getBoundingClientRect().height + bar.getBoundingClientRect().height + 4);
          }
        } catch (_) { /* retain bounded fallback during frame navigation */ }
      }
      panel.style.height = `${Math.min(preferred, Math.max(120, innerHeight - top - bottom))}px`;
    };
    const dismiss = () => {
      contentObserver?.disconnect();
      panel.remove(); window.removeEventListener('resize', position);
      window.removeEventListener('message', receive); document.removeEventListener('keydown', escape);
      window.removeEventListener('pagehide', dismiss);
      document.getElementById('biggyMedia')?.focus({preventScroll: true});
    };
    const escape = event => { if (event.key === 'Escape') { event.preventDefault(); dismiss(); } };
    const receive = event => {
      if (event.origin !== location.origin || event.source !== frame.contentWindow) return;
      if (event.data?.type === 'argus-audio-close') dismiss();
      if (event.data?.type === 'argus-audio-library') select('library');
    };
    frame.addEventListener('load', () => {
      frame.contentWindow?.postMessage({type: 'argus-audio-view', view: selected}, location.origin);
      // Both frames use the authenticated same-origin bridges. Escape works inside either.
      try {
        frame.contentDocument?.addEventListener('keydown', escape);
        if (frame.getAttribute('src') === '/biggy-music/' && frame.contentDocument?.head) {
          const doc = frame.contentDocument;
          if (!doc.getElementById('argus-library-layout')) {
            const style = doc.createElement('link');
            style.id = 'argus-library-layout'; style.rel = 'stylesheet';
            style.href = '/static/audio-library.css?v=20260927-fit1'; doc.head.append(style);
          }
        }
        contentObserver?.disconnect();
        const content = frame.contentDocument?.querySelector('main');
        if (content) {
          contentObserver = new ResizeObserver(position);
          contentObserver.observe(content);
        }
        position();
      } catch (_) { /* origin guard */ }
    });
    close.addEventListener('click', dismiss);
    bar.append(title, nav, close); panel.append(bar, frame); document.body.append(panel);
    window.addEventListener('resize', position); window.addEventListener('message', receive);
    document.addEventListener('keydown', escape); window.addEventListener('pagehide', dismiss);
    select('receiver'); position(); close.focus({preventScroll: true});
  }

  function installBiggyVisionSurfaceLifecycle() {
    if (biggyVisionSurfaceBound) return;
    biggyVisionSurfaceBound = true;
    window.addEventListener('resize', () => {
      if (biggyVisionSurfacePanel) positionBiggyVisionSurface();
    });
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !biggyVisionSurfacePanel) return;
      // Prefer closing the menu first when both are conceptually open.
      const menu = document.getElementById('biggyVisionMenu');
      if (menu && !menu.hidden) return;
      event.preventDefault();
      closeBiggyVisionSurface();
    }, true);
    window.addEventListener('pagehide', () => {
      closeBiggyVisionSurface({ restoreFocus: false });
    });
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden') {
        // Tab switch: release active display-media tracks without tearing the panel.
        signalBiggyVisionCaptureRelease();
      }
    });
  }

  function positionBiggyVisionMenu(wrap, menu) {
    if (!wrap || !menu || menu.hidden) return;
    menu.style.left = '50%';
    menu.style.right = 'auto';
    menu.style.transform = 'translateX(-50%)';
    const rect = menu.getBoundingClientRect();
    const pad = 8;
    let shift = 0;
    if (rect.left < pad) shift = pad - rect.left;
    else if (rect.right > window.innerWidth - pad) {
      shift = (window.innerWidth - pad) - rect.right;
    }
    if (shift) menu.style.transform = `translateX(calc(-50% + ${shift}px))`;
    const after = menu.getBoundingClientRect();
    if (after.bottom > window.innerHeight - pad) {
      menu.style.top = 'auto';
      menu.style.bottom = 'calc(100% + 8px)';
    } else {
      menu.style.top = 'calc(100% + 8px)';
      menu.style.bottom = 'auto';
    }
  }

  function makeVisionControl() {
    const wrap = el('span', 'biggy-vision-wrap');
    wrap.setAttribute('data-testid', 'biggy-vision-wrap');
    const items = BIGGY_VISION_MENU_ENTRIES.map((entry) => (
      `<button type="button" role="menuitem" class="biggy-vision-menu-item" `
      + `data-panel="${entry.panel}" data-testid="biggy-vision-${entry.panel}">`
      + `${entry.label}</button>`
    )).join('');
    wrap.innerHTML =
      '<button id="biggyVision" class="biggy-fleet-machine is-offline" type="button" '
      + 'data-testid="biggy-vision" aria-expanded="false" aria-haspopup="menu" '
      + 'aria-pressed="false" aria-controls="biggyVisionMenu" '
      + 'title="Open ARGUS Vision control panels">'
      + '<span class="biggy-fleet-state" aria-hidden="true"></span>'
      + '<span>VISION</span></button>'
      + `<div id="biggyVisionMenu" class="biggy-vision-menu" role="menu" `
      + 'aria-label="ARGUS Vision control panels" hidden data-testid="biggy-vision-menu">'
      + items
      + '</div>';
    installBiggyVisionMenu(wrap);
    return wrap;
  }

  function installBiggyVisionMenu(wrap) {
    const toggle = wrap && wrap.querySelector('#biggyVision');
    const menu = wrap && wrap.querySelector('#biggyVisionMenu');
    if (!toggle || !menu || toggle.dataset.bound === '1') return;
    toggle.dataset.bound = '1';

    const setOpen = (open) => {
      if (open) {
        // Settings are on-demand; hide them so the VISION menu stays clickable
        // without stopping a live camera feed or Presentation recording.
        try {
          if (window.BiggyTdCameraOverlay && typeof window.BiggyTdCameraOverlay.closeSettings === 'function') {
            window.BiggyTdCameraOverlay.closeSettings();
          }
        } catch (_err) { /* ignore */ }
        try {
          if (window.BiggyPresentation && typeof window.BiggyPresentation.closeSettings === 'function') {
            window.BiggyPresentation.closeSettings();
          }
        } catch (_err) { /* ignore */ }
      }
      menu.hidden = !open;
      wrap.classList.toggle('is-menu-open', !!open);
      syncVisionToggleSelection();
      if (open) {
        positionBiggyVisionMenu(wrap, menu);
        const first = menu.querySelector('[role="menuitem"]');
        if (first) first.focus({ preventScroll: true });
      } else {
        menu.style.left = '';
        menu.style.right = '';
        menu.style.top = '';
        menu.style.bottom = '';
        menu.style.transform = '';
      }
    };

    const close = () => {
      if (menu.hidden) return;
      setOpen(false);
    };

    toggle.addEventListener('click', (event) => {
      event.preventDefault();
      event.stopPropagation();
      setOpen(menu.hidden);
    });

    menu.addEventListener('click', (event) => {
      const item = event.target instanceof Element
        ? event.target.closest('[role="menuitem"][data-panel]')
        : null;
      if (!item || !menu.contains(item)) return;
      event.preventDefault();
      event.stopPropagation();
      const panel = String(item.getAttribute('data-panel') || '');
      close();
      openBiggyVisionSurface(panel);
    });

    menu.addEventListener('keydown', (event) => {
      const items = Array.from(menu.querySelectorAll('[role="menuitem"]'));
      if (!items.length) return;
      const index = items.indexOf(document.activeElement);
      if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
        event.preventDefault();
        const next = items[(Math.max(index, 0) + 1) % items.length];
        next.focus({ preventScroll: true });
      } else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
        event.preventDefault();
        const prev = items[(index <= 0 ? items.length : index) - 1];
        prev.focus({ preventScroll: true });
      } else if (event.key === 'Home') {
        event.preventDefault();
        items[0].focus({ preventScroll: true });
      } else if (event.key === 'End') {
        event.preventDefault();
        items[items.length - 1].focus({ preventScroll: true });
      } else if (event.key === 'Enter' || event.key === ' ') {
        const item = event.target instanceof Element
          ? event.target.closest('[role="menuitem"][data-panel]')
          : null;
        if (!item || !menu.contains(item)) return;
        event.preventDefault();
        const panel = String(item.getAttribute('data-panel') || '');
        close();
        openBiggyVisionSurface(panel);
      }
    });

    if (window.__biggyVisionMenuDocBound) return;
    window.__biggyVisionMenuDocBound = true;

    document.addEventListener('click', (event) => {
      const liveMenu = document.getElementById('biggyVisionMenu');
      const liveToggle = document.getElementById('biggyVision');
      const liveWrap = liveToggle && liveToggle.closest('.biggy-vision-wrap');
      if (!liveMenu || !liveToggle || !liveWrap || liveMenu.hidden) return;
      const target = event.target;
      if (target instanceof Node && liveWrap.contains(target)) return;
      liveMenu.hidden = true;
      liveWrap.classList.remove('is-menu-open');
      syncVisionToggleSelection();
    }, true);

    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape') return;
      const liveMenu = document.getElementById('biggyVisionMenu');
      const liveToggle = document.getElementById('biggyVision');
      const liveWrap = liveToggle && liveToggle.closest('.biggy-vision-wrap');
      if (!liveMenu || !liveToggle || liveMenu.hidden) return;
      event.preventDefault();
      liveMenu.hidden = true;
      if (liveWrap) liveWrap.classList.remove('is-menu-open');
      syncVisionToggleSelection();
      liveToggle.focus({ preventScroll: true });
    }, true);

    window.addEventListener('resize', () => {
      const liveMenu = document.getElementById('biggyVisionMenu');
      const liveToggle = document.getElementById('biggyVision');
      const liveWrap = liveToggle && liveToggle.closest('.biggy-vision-wrap');
      if (!liveMenu || !liveWrap || liveMenu.hidden) return;
      positionBiggyVisionMenu(liveWrap, liveMenu);
    });
  }

  function renderFleetStrip(strip, payload, receipt = fleetLastReceipt) {
    if (!strip || !payload || !Array.isArray(payload.machines)) return;
    const machines = payload.machines;
    const generated = Number(payload.generated_at) * 1000;
    const previous = Number(strip.dataset.railFleetObservedAt || 0);
    if (!Number.isFinite(generated) || generated <= 0 || generated < previous) return;
    strip.dataset.railFleetObservedAt = String(generated);
    fleetLastPayload = payload;
    strip.querySelector('[data-fleet-source-status]')?.remove();
    if (!strip.querySelector('.biggy-fleet-strip-label')) {
      const label = el('span', 'biggy-fleet-strip-label'); label.textContent = 'FLEET'; strip.prepend(label);
    }
    machines.forEach((machine) => {
      let button = Array.from(strip.querySelectorAll('.biggy-fleet-machine')).find(node => node.dataset.machine === machine.id && !isChiefFleetStaticButton(node));
      const freshButton = !button;
      if (!button) button = el('button', 'biggy-fleet-machine');
      // cockpit-rail-status alone owns availability color; machine state remains detail.
      button.classList.remove('is-online', 'is-busy', 'is-error', 'is-offline');
      button.dataset.fleetReportedState = machine.state || 'unknown';
      delete button.dataset.railFleetRequestFailedAt;
      button.type = 'button';
      button.dataset.machine = machine.id;
      button.dataset.kind = machine.kind;
      const observed = Number(payload.generated_at) * 1000;
      // Availability describes this button's launch route, not a logged-in
      // desktop, running model or worker coding capability.
      let routeValid = false;
      if (machine.kind === 'hermes' && machine.id === 'SMEDLEY') {
        routeValid = !!smedleyWebUiUrl();
      } else if (machine.kind === 'rdp') {
        routeValid = !!acceptedPrismDesktopUrl(machine.launch_url, machine.prism_host);
      } else if (machine.kind === 'web' && machine.id === 'PLATO') {
        try {
          const target = new URL(String(machine.launch_url || ''));
          routeValid = target.protocol === 'https:' && !target.username && !target.password
            && target.hostname === '192.168.0.25' && target.pathname === '/';
        } catch (_) { routeValid = false; }
      }
      const reportedReachable = machine.state === 'online' || machine.state === 'busy';
      // Owner confirmed successful Smedley NAS login October 5. Availability
      // still follows the current reachability report; TLS trust is advisory.
      recordRailEvidence(button, !routeValid ? false : reportedReachable ? true : machine.state === 'error' ? false : null,
        machine.id === 'PLATO' ? (!routeValid ? 'The PLATO NAS launch route is invalid or missing.'
          : !reportedReachable ? `Existing PLATO reachability report: ${machine.detail || machine.state || 'unavailable'}.`
          : 'Current fleet report says PLATO is reachable. Rick confirmed successful TrueNAS login on Smedley October 5. Certificate advisory: the current self-signed certificate covers localhost, not 192.168.0.25; browser trust is not repaired.')
          : machine.id === 'SMEDLEY' ? !routeValid ? 'The Smedley launch route is invalid or missing.' : !reportedReachable ? 'Smedley desktop history was verified after repair, but the current fleet reachability report is unavailable.' : 'Smedley current-profile desktop history, attribution, scroll and unsent input verified after repair by mounted QA October 4. Mobile and foreign-profile restoration remain unverified.'
          : !routeValid ? 'The intended launch route is invalid or missing.'
          : !reportedReachable ? `Existing fleet reachability report: ${machine.detail || machine.state || 'unavailable'}.`
          : machine.kind === 'rdp' ? 'Existing fleet report says the target is reachable and its accepted remote-desktop entry can be opened. Desktop sign-in is separate.'
          : machine.kind === 'hermes' ? 'Existing fleet report says Smedley is reachable and the Smedley GUI launch route is available.'
          : 'Existing fleet report says the NAS is reachable and its login entry is available. Signing in is separate.',
        Number.isFinite(observed) && observed > 0 ? observed : 0, receipt);
      button.title = fleetButtonTitle(machine);
      button.setAttribute('aria-label', button.title);
      button.innerHTML = `<span class="biggy-fleet-state" aria-hidden="true"></span><span>${machine.label}</span>`;
      button.__biggyFleetMachine = machine;
      if (freshButton) {
        button.addEventListener('click', (event) => {
          event.preventDefault();
          const machine = button.__biggyFleetMachine;
          launchFleetMachine(machine);
        });
        strip.appendChild(button);
      }
    });
    ensureChiefFleetControl(strip);
  }

  async function refreshFleetStrip(strip) {
    if (!strip || !strip.isConnected || document.hidden || strip.__fleetRequestInFlight) return;
    strip.__fleetRequestInFlight = true;
    const controller = new AbortController();
    const started = performance.now();
    const timeout = window.setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(FLEET_STATUS_PATH, { credentials: 'same-origin', cache: 'no-store', signal: controller.signal });
      if (!response.ok) throw new Error(`fleet status ${response.status}`);
      const payload = await response.json();
      if (!Array.isArray(payload?.machines) || !Number.isFinite(Number(payload.generated_at)) || Number(payload.generated_at) <= 0) throw new Error('fleet source schema');
      if (Number(payload.generated_at) * 1000 < Number(strip.dataset.railFleetObservedAt || 0)) return;
      if (strip.isConnected) {
        const responseClock = Date.parse(response.headers.get('Date') || '');
        const sourceAge = responseClock + 1000 - Number(payload.generated_at) * 1000;
        // Missing/contradictory response clocks cannot establish fresh availability.
        fleetLastReceipt = { receivedMono: performance.now(), ageAtReceipt: Number.isFinite(sourceAge) && sourceAge >= -1000
          ? Math.max(0, sourceAge, performance.now() - started) : 45000 };
        renderFleetStrip(strip, payload, fleetLastReceipt);
        // Cache only launch/status metadata, never extend its freshness on reload.
        try { const encoded = JSON.stringify(payload); if (encoded.length <= 16000) sessionStorage.setItem(fleetCacheKey, encoded); } catch (_) {}
      }
    } catch (_) {
      if (!strip.isConnected) return;
      let status = strip.querySelector('[data-fleet-source-status]');
      if (!status) { status = el('span', 'biggy-fleet-strip-label'); status.dataset.fleetSourceStatus = 'true'; strip.appendChild(status); }
      status.textContent = 'Fleet status unavailable';
      status.setAttribute('role', 'status');
      strip.querySelectorAll('.biggy-fleet-machine').forEach((button) => {
        if (isChiefFleetStaticButton(button)) return;
        // Request failure is not a fresh machine-down observation. Preserve the
        // last report's original time; the shared qualifier expires it to unknown.
        button.dataset.railFleetRequestFailedAt = String(Date.now());
      });
    } finally {
      window.clearTimeout(timeout);
      strip.__fleetRequestInFlight = false;
    }
  }

  function ensureTopRailGroup() {
    const mainChat = document.getElementById('mainChat');
    if (!mainChat) return null;
    let group = mainChat.querySelector('#biggyTopRailGroup');
    if (!group) {
      group = el('div', 'biggy-top-rail-group');
      group.id = 'biggyTopRailGroup';
      group.setAttribute('data-testid', 'biggy-top-rail-group');
      mainChat.appendChild(group);
    }
    return group;
  }

  function installFleetStrip() {
    const group = ensureTopRailGroup();
    if (!group) return null;
    document.querySelectorAll('.biggy-fleet-strip').forEach((node) => node.remove());
    const strip = el('nav', 'biggy-fleet-strip');
    strip.id = 'biggyFleetStrip';
    strip.setAttribute('aria-label', 'Fleet machine status and launch controls');
    strip.setAttribute('data-testid', 'biggy-fleet-strip');
    group.appendChild(strip);
    // A retained catalog keeps launch controls through reload without claiming current status.
    if (!fleetLastPayload) {
      try {
        const cached = JSON.parse(sessionStorage.getItem(fleetCacheKey) || 'null');
        const ids = new Set(['SMEDLEY', 'THUNDERDOME', 'HAL9000', 'PROMETHEUS', 'PLATO', 'HEPHAESTUS']);
        if (cached?.schema === 'biggy.fleet_status.v1' && Number(cached.generated_at) > 0
            && Array.isArray(cached.machines) && cached.machines.length <= 6
            && cached.machines.every(machine => ids.has(machine.id))) fleetLastPayload = cached;
      } catch (_) {}
    }
    // Keep source-backed controls through shell rebuilds, retaining their original timestamps.
    if (fleetLastPayload) renderFleetStrip(strip, fleetLastPayload);
    ensureChiefFleetControl(strip);
    if (!fleetLastPayload) { const status = el('span', 'biggy-fleet-strip-label'); status.dataset.fleetSourceStatus = 'true'; status.textContent = 'Loading fleet status…'; status.setAttribute('role', 'status'); strip.appendChild(status); }
    if (!fleetVisibilityHandlerInstalled) {
      fleetVisibilityHandlerInstalled = true;
      document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshFleetStrip(document.getElementById('biggyFleetStrip')).catch(() => {}); });
    }
    refreshFleetStrip(strip).catch(() => {});
    if (fleetStatusTimer) window.clearInterval(fleetStatusTimer);
    fleetStatusTimer = window.setInterval(() => refreshFleetStrip(strip).catch(() => {}), 15000);
    return strip;
  }

  let sharedCenterlineTimer = null;
  let railDeckResizeObserver = null;

  function syncBiggySharedCenterline() {
    sharedCenterlineTimer = null;
    const prompt = document.getElementById('composerBox');
    const deck = document.getElementById('biggyPromptDeck');
    const mainChat = document.getElementById('mainChat');
    if (!prompt || !mainChat) return;
    const hermesStrip = document.getElementById('biggyHermesStrip');
    // Hermes owns the rail's natural, calculated width. Measure that actual
    // rendered surface and give the PA + prompt deck the same pixel width.
    // Do not impose a width on the rail; that changes its button geometry.
    if (hermesStrip) hermesStrip.style.removeProperty('width');
    const railWidth = hermesStrip ? Math.round(hermesStrip.getBoundingClientRect().width) : 0;
    if (deck && railWidth) {
      deck.style.setProperty('width', `${railWidth}px`);
    }
    const axisRect = (deck || prompt).getBoundingClientRect();
    const railDock = document.getElementById('biggyTravelMapDialog');
    if (railDock && !railDock.hidden) {
      const topRail = document.getElementById('biggyTopRailGroup');
      const parent = railDock.offsetParent || mainChat;
      const top = Math.max(12, (topRail?.getBoundingClientRect().bottom || 0) + 12);
      railDock.style.setProperty('--biggy-rail-panel-top', `${Math.ceil(top - parent.getBoundingClientRect().top)}px`);
      const available = Math.max(0, Math.min(axisRect.top, window.innerHeight) - railDock.getBoundingClientRect().top - 12);
      const value = `${Math.floor(available)}px`;
      if (railDock.style.getPropertyValue('--biggy-rail-panel-height') !== value) {
        railDock.style.setProperty('--biggy-rail-panel-height', value);
        scheduleTravelMapCameraFit('resize');
      }
    }
    // The label, prompt deck, and Hermes rail carry a 6px optical correction
    // so the G in A.R.G.U.S. sits on the fixed Orb axis. Remove that display
    // offset here so the Orb and upper rails retain the true layout center.
    const masterX = axisRect.left + (axisRect.width / 2) - 6;
    const placeOnMaster = (node) => {
      if (!node || !node.offsetParent) return;
      const parentRect = node.offsetParent.getBoundingClientRect();
      node.style.left = `${masterX - parentRect.left}px`;
    };
    placeOnMaster(document.getElementById('biggyTopRailGroup'));
    // The reactor/readout is one docked unit: center it over the same prompt
    // axis and place its bottom edge immediately above the prompt deck.
    const reactor = document.getElementById('biggyArgusReactor');
    if (reactor && reactor.offsetParent) {
      if (reactor.dataset.objectPositioned !== '1') {
        const parentRect = reactor.offsetParent.getBoundingClientRect();
        reactor.style.left = `${masterX - parentRect.left}px`;
        reactor.style.top = `${Math.round(axisRect.top - parentRect.top - reactor.offsetHeight - 8)}px`;
        reactor.style.bottom = 'auto';
      }
    }
    const frame = document.getElementById('biggyV6World');
    if (frame && frame.contentWindow) {
      try {
        frame.contentWindow.postMessage({ type: 'biggy-home-centerline-sync' }, window.location.origin);
      } catch (_) {}
    }
  }

  function scheduleBiggySharedCenterline() {
    if (sharedCenterlineTimer !== null) clearTimeout(sharedCenterlineTimer);
    sharedCenterlineTimer = setTimeout(syncBiggySharedCenterline, 80);
  }
  window.scheduleBiggySharedCenterline = scheduleBiggySharedCenterline;

  function installBiggyDeckLayoutObserver(mainChat) {
    if (railDeckResizeObserver) railDeckResizeObserver.disconnect();
    if (typeof ResizeObserver === 'function') {
      railDeckResizeObserver = new ResizeObserver(scheduleBiggySharedCenterline);
      const deck = document.getElementById('biggyPromptDeck');
      if (deck) railDeckResizeObserver.observe(deck);
      const topRail = document.getElementById('biggyTopRailGroup');
      if (topRail) railDeckResizeObserver.observe(topRail);
    }
    if (sharedCenterlineLayoutObserver) sharedCenterlineLayoutObserver.disconnect();
    sharedCenterlineLayoutObserver = null;
    if (!mainChat || typeof MutationObserver !== 'function') return;
    sharedCenterlineLayoutObserver = new MutationObserver(scheduleBiggySharedCenterline);
    sharedCenterlineLayoutObserver.observe(document.body, { attributes: true, attributeFilter: ['class', 'style'] });
    sharedCenterlineLayoutObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-workspace-panel'] });
  }

  function installCockpitStrip(header) {
    const controls = header && header.querySelector('.biggy-brand-controls');
    const group = ensureTopRailGroup();
    if (!controls || !group) return null;
    document.querySelectorAll('.biggy-cockpit-strip').forEach((node) => node.remove());

    const strip = el('nav', 'biggy-cockpit-strip');
    strip.id = 'biggyCockpitStrip';
    strip.setAttribute('aria-label', 'Biggy cockpit controls');
    strip.setAttribute('data-testid', 'biggy-cockpit-strip');
    strip.innerHTML = '<span class="biggy-fleet-strip-label">COCKPIT</span>';
    strip.appendChild(makeHomeControl());
    strip.appendChild(makeSpeechSyncControl());

    const filter = el('button', 'biggy-fleet-machine biggy-cockpit-filter is-online');
    filter.type = 'button';
    filter.title = 'Filter the galaxy by RAG directory';
    filter.setAttribute('aria-label', filter.title);
    filter.innerHTML = '<span class="biggy-fleet-state" aria-hidden="true"></span><span>FILTER</span>';
    filter.addEventListener('click', (event) => {
      event.preventDefault();
      setArgusRagPanelVisible(true, document.getElementById('biggyCockpitRag'), true);
      // FILTER is an open intent, not the category rail's collapse toggle.
      const filterDock = ensureTravelMapDialog();
      if (typeof filterDock?.__biggySetActiveCategory !== 'function') return;
      filterDock.__biggySetActiveCategory('filter', { open: true });
      void refreshGalaxyFilterPanel(filterDock);
    });
    filter.dataset.railLocalReady = "true";
    strip.appendChild(filter);

    const rag = el('button', 'biggy-fleet-machine biggy-cockpit-rag is-offline');
    rag.id = 'biggyCockpitRag';
    rag.type = 'button';
    rag.setAttribute('aria-pressed', 'false');
    rag.innerHTML = '<span class="biggy-fleet-state" aria-hidden="true"></span><span>RAG</span>';
    rag.addEventListener('click', (event) => {
      event.preventDefault();
      const overview = document.getElementById('biggyArgusRagOverview');
      setArgusRagPanelVisible(!!(overview && overview.hidden), rag, true);
    });
    strip.appendChild(rag);
    // Every new Biggy surface opens as an unobstructed starfield. RAG is the
    // explicit operator reveal for both the ingest picture and graph corpus.
    setArgusRagPanelVisible(false, rag, false);

    const ptt = controls.querySelector('#biggyPtt');
    const vision = controls.querySelector('.biggy-vision-wrap') || makeVisionControl();
    const route = controls.querySelector('#biggyAudioRoute');
    // Exact COCKPIT action order after RAG: PTT → VISION → ROOM.
    // PTT/ROOM keep cockpit-action availability chrome; RAG/VISION use fleet-state
    // dots so availability never conflates with selection border/text.
    [ptt, vision, route].forEach((node) => {
      if (!node) return;
      if (node === vision) {
        const nested = node.querySelector('button');
        if (nested) nested.classList.add('biggy-fleet-machine');
      } else if (node.tagName === 'BUTTON') {
        node.classList.add('biggy-fleet-machine', 'biggy-cockpit-action');
      }
      strip.appendChild(node);
    });
    const media = document.createElement('button');
    media.type = 'button';
    media.id = 'biggyMedia';
    media.className = 'biggy-fleet-machine biggy-cockpit-action ok';
    media.textContent = 'AUDIO';
    media.title = 'Speaker playback and volume';
    media.addEventListener('click', openBiggyAudioPane);
    media.dataset.railLocalReady = 'true';
    strip.appendChild(media);
    if (ptt) ptt.textContent = 'PTT';
    controls.remove();
    group.prepend(strip);
    installCockpitServiceAvailabilityPolling();
    return strip;
  }

  function installHermesStrip(mainChat) {
    const layout = document.querySelector('.layout');
    if (!layout) return null;
    document.querySelectorAll('.biggy-hermes-strip').forEach((node) => node.remove());
    const strip = el('nav', 'biggy-hermes-strip');
    strip.id = 'biggyHermesStrip';
    strip.setAttribute('aria-label', 'Hermes interface controls');
    strip.setAttribute('data-testid', 'biggy-hermes-strip');
    strip.innerHTML = '<span class="biggy-fleet-strip-label">HERMES</span>';
    const selectPanel = async (panel, button) => {
      documentPresentationSurfaceSerial++;
      const main = document.querySelector('main.main');
      closeBiggyToolsSurfaces();
      setBiggyPaRailOpen(false, { closeCards: true });
      const current = main && main.dataset.biggyHermesPanel;
      // A second tap on the active utility panel returns the operator to chat.
      const next = current === panel && panel !== 'chat' ? 'chat' : panel;
      if (typeof window.switchPanel === 'function') await window.switchPanel(next);
      if (main) {
        if (next === 'chat') delete main.dataset.biggyHermesPanel;
        else main.dataset.biggyHermesPanel = next;
      }
      strip.querySelectorAll('.biggy-hermes-panel').forEach((node) => {
        const active = node === button && next !== 'chat';
        node.classList.toggle('active', active);
        node.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
      syncBiggyHermesPanelClose();
    };
    HERMES_RAIL_PANELS.forEach(([panel, label]) => {
      const button = el('button', 'biggy-fleet-machine biggy-hermes-panel is-online');
      button.type = 'button';
      button.dataset.panel = panel;
      button.setAttribute('aria-pressed', 'false');
      button.title = `Open Hermes ${label.toLowerCase()}`;
      button.innerHTML = `<span class="biggy-fleet-state" aria-hidden="true"></span><span>${label}</span>`;
      button.addEventListener('click', async (event) => {
        event.preventDefault();
        // Launch native Hermes panels in place. Never reparent its controls:
        // the renderer owns those nodes and replaces them during updates.
        await selectPanel(panel, button);
      });
      strip.appendChild(button);
    });
    const tools = el('button', 'biggy-fleet-machine biggy-hermes-panel biggy-hermes-tools is-online');
    tools.type = 'button';
    tools.dataset.panel = 'tools';
    tools.setAttribute('aria-pressed', 'false');
    tools.title = 'Open Smedley engineering tools';
    tools.innerHTML = '<span class="biggy-fleet-state" aria-hidden="true"></span><span>TOOLS</span>';
    tools.addEventListener('click', async (event) => {
      event.preventDefault();
      const rail = ensureBiggyToolsRail();
      const open = rail.hidden;
      if (!open) {
        closeBiggyToolsSurfaces();
        return;
      }
      await closeBiggyHermesPanelSurfaces();
      setBiggyPaRailOpen(false, { closeCards: true });
      rail.hidden = false;
      tools.classList.add('active');
      tools.setAttribute('aria-pressed', 'true');
      syncArgusOrbMenuFromHermes();
      await populateBiggyToolsRail(rail);
    });
    strip.appendChild(tools);
    // The production controls remain the single function owners, but the
    // authored Orb menu is now their visible and interactive surface.
    strip.classList.add('biggy-hermes-orb-source');
    strip.setAttribute('aria-hidden', 'true');
    layout.appendChild(strip);
    syncArgusOrbMenuFromHermes();
    return strip;
  }

  function syncArgusOrbMenuFromHermes() {
    const dock = document.getElementById('biggyArgusReactor');
    const strip = document.getElementById('biggyHermesStrip');
    const orb = dock && dock.querySelector('#j-orb');
    if (!dock || !strip || !orb) return;
    const sources = Array.from(strip.querySelectorAll('.biggy-hermes-panel'));
    if (orb.dataset.actionBound !== '1') {
      orb.dataset.actionBound = '1';
      orb.addEventListener('argus-cockpit-action', (event) => {
        const action = String(event.detail?.action || '').trim().toLowerCase();
        const owner = Array.from(document.querySelectorAll('#biggyHermesStrip .biggy-hermes-panel'))
          .find((source) => source.textContent.trim().toLowerCase() === action);
        if (!owner) return;
        owner.click();
        window.setTimeout(syncArgusOrbMenuFromHermes, 0);
        window.setTimeout(syncArgusOrbMenuFromHermes, 160);
      });
    }
    const active = sources
      .filter((source) => source.classList.contains('active') || source.getAttribute('aria-pressed') === 'true')
      .map((source) => source.textContent.trim().toLowerCase());
    if (typeof orb.setActiveActions === 'function') orb.setActiveActions(active);
  }

  let smedleyToolsLoadPromise = null;

  function loadBiggySharedAsset(kind, url) {
    const selector = `${kind}[data-biggy-shared-asset="${url}"]`;
    const existing = document.querySelector(selector);
    if (existing?.dataset.biggySharedReady === 'true') return Promise.resolve();
    return new Promise((resolve, reject) => {
      const node = existing || document.createElement(kind);
      const finish = () => { node.dataset.biggySharedReady = 'true'; resolve(); };
      node.addEventListener('load', finish, { once: true });
      node.addEventListener('error', () => reject(new Error(`Could not load ${url}`)), { once: true });
      if (existing) return;
      node.dataset.biggySharedAsset = url;
      if (kind === 'link') { node.rel = 'stylesheet'; node.href = url; }
      else { node.src = url; node.async = false; }
      document.head.appendChild(node);
    });
  }

  function ensureSharedSmedleyTools() {
    if (window.SmedleyEngineeringTools) return Promise.resolve(window.SmedleyEngineeringTools);
    if (!smedleyToolsLoadPromise) {
      smedleyToolsLoadPromise = (async () => {
        await Promise.all(SMEDLEY_TOOL_ASSETS.styles.map((url) => loadBiggySharedAsset('link', url)));
        for (const url of SMEDLEY_TOOL_ASSETS.scripts) await loadBiggySharedAsset('script', url);
        if (!window.SmedleyEngineeringTools) throw new Error('Smedley engineering tools did not initialize');
        return window.SmedleyEngineeringTools;
      })().catch((error) => { smedleyToolsLoadPromise = null; throw error; });
    }
    return smedleyToolsLoadPromise;
  }

  function ensureBiggyToolsRail() {
    let rail = document.getElementById('biggyToolsRail');
    if (rail) return rail;
    const layout = document.querySelector('.layout');
    rail = el('aside', 'biggy-tools-rail');
    rail.id = 'biggyToolsRail';
    rail.hidden = true;
    rail.setAttribute('aria-label', 'Smedley engineering tools');
    rail.innerHTML = '<h2 class="biggy-tools-rail-title">ENGINEERING TOOLS</h2><div class="biggy-tools-rail-body"><span>Loading tools…</span></div>';
    layout?.appendChild(rail);
    return rail;
  }

  // Presentation-only filter for Biggy's Smedley project-review dialog.
  // Underlying session history / API payloads stay intact; this only decides
  // what the review pane should show to the owner.
  function biggyProjectReviewMessageText(message) {
    let value = message && message.content;
    if (Array.isArray(value)) {
      value = value.map((part) => {
        if (typeof part === 'string') return part;
        return part && typeof part === 'object' ? (part.text || part.content || '') : '';
      }).join('\n');
    } else if (value && typeof value === 'object') {
      value = value.text || value.content || '';
    }
    return String(value || '').trim();
  }

  // Only a send in THIS tab arms speech. Opening history/polling never does.
  // Generation invalidation releases queued preparation on close/cancel/switch.
  function createProjectReviewSpeechGate() {
    let generation = 0;
    let armed = null;
    return {
      arm(projectId, baselineId) {
        generation += 1;
        armed = { projectId, baselineId, generation };
      },
      reset() { generation += 1; armed = null; },
      take(candidate) {
        if (!armed || !candidate || candidate.id === armed.baselineId) return null;
        const ticket = { projectId: armed.projectId, replyId: candidate.id, generation };
        armed = null;
        return ticket;
      },
      valid(ticket) { return !!ticket && ticket.generation === generation; },
    };
  }

  function biggyProjectReviewOwnerVisibleText(raw) {
    const text = String(raw || '');
    const ownerMarker = text.lastIndexOf('Owner message:');
    return (ownerMarker >= 0 ? text.slice(ownerMarker) : text).replace(/^Owner message:\s*/i, '').trim();
  }

  function biggyProjectReviewTryParseJson(text) {
    const raw = String(text || '').trim();
    if (!raw) return null;
    // Use char codes so source extractors that ignore string quotes stay balanced.
    const opener = raw.charCodeAt(0);
    if (opener !== 123 && opener !== 91) return null;
    try { return JSON.parse(raw); } catch (_error) { return null; }
  }

  function biggyProjectReviewIsInternalPayload(parsed) {
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return false;
    if (Array.isArray(parsed.todos)) return true;
    if (parsed.approval != null || parsed.approval_id != null || Array.isArray(parsed.approvals)) return true;
    if (parsed.tool_calls != null || parsed.tool_call_id != null || parsed._partial_tool_calls != null) return true;
    if (typeof parsed.name === 'string' && (parsed.arguments != null || parsed.input != null || parsed.parameters != null)) return true;
    if (typeof parsed.command === 'string' || typeof parsed.cmd === 'string' || typeof parsed.shell_command === 'string') return true;
    if ((parsed.ok != null || parsed.status != null) && (parsed.result != null || parsed.output != null || parsed.stdout != null)) return true;
    return false;
  }

  function biggyProjectReviewProgressSummary(payload) {
    const todos = Array.isArray(payload?.todos) ? payload.todos : [];
    if (!todos.length) return '';
    const lines = todos.map((todo) => {
      if (!todo || typeof todo !== 'object') return '';
      const status = String(todo.status || 'pending').replace(/_/g, ' ');
      const content = String(todo.content || todo.title || todo.id || '').trim();
      return content ? `${status}: ${content}` : '';
    }).filter(Boolean);
    if (!lines.length) return '';
    const summary = payload.summary && typeof payload.summary === 'object' ? payload.summary : {};
    const counts = ['completed', 'in_progress', 'pending', 'cancelled']
      .map((key) => {
        const count = Number(summary[key] || 0);
        return count > 0 ? `${count} ${key.replace(/_/g, ' ')}` : '';
      })
      .filter(Boolean);
    const head = counts.length ? `Review progress (${counts.join(', ')}):` : 'Review progress:';
    return `${head}\n${lines.slice(0, 8).join('\n')}`;
  }

  function biggyProjectReviewCancelButtonState(dialogPayload) {
    const streaming = !!dialogPayload?.is_streaming;
    const streamId = String(dialogPayload?.cancel_stream_id || '').trim();
    const canCancel = streaming && !!streamId;
    return {
      hidden: !canCancel,
      disabled: !canCancel,
      recommended: !!dialogPayload?.cancel_recommended,
      streamId,
    };
  }

  function formatBiggyProjectReviewDialogTurns(messages) {
    const turns = [];
    for (const message of (Array.isArray(messages) ? messages : [])) {
      if (!message || message._hidden || message.tool_only) continue;
      const role = String(message.role || '');
      if (role === 'tool' || role === 'system' || role === 'developer') continue;
      const raw = biggyProjectReviewMessageText(message);
      if (role === 'user') {
        const content = biggyProjectReviewOwnerVisibleText(raw);
        if (!content) continue;
        turns.push({ role: 'owner', content, kind: 'owner' });
        continue;
      }
      if (role !== 'assistant') continue;
      if (!raw) continue;
      const parsed = biggyProjectReviewTryParseJson(raw);
      if (parsed && biggyProjectReviewIsInternalPayload(parsed)) {
        if (Array.isArray(parsed.todos)) {
          const summary = biggyProjectReviewProgressSummary(parsed);
          if (summary) turns.push({ role: 'smedley', content: summary, kind: 'progress' });
        }
        continue;
      }
      if (parsed) {
        const opener = raw.charCodeAt(0);
        if (opener === 123 || opener === 91) continue;
      }
      turns.push({ role: 'smedley', content: raw, kind: 'prose' });
    }
    return turns;
  }

  function createReviewDictation(options) {
    const {input,button,status,projectId,visible}=options;
    if(!window.BiggyReviewDictation||!window.BiggyInputCapture||!window.BiggyCapture){
      button.addEventListener('click',()=>{status.textContent='Review input permission is not ready. You can still type your prompt.';});
      return {cancel(){},toggle(){}};
    }
    const dictation=new window.BiggyReviewDictation({input,projectId,visible,
      profile:()=>String(typeof S!=='undefined'?(S.activeProfile||S.session?.profile||''):''),contextSerial:()=>window.__biggyPromptSelectionSerial?.(),permissions:window.BiggyInputCapture,arbiter:window.BiggyCapture,
      paint:(phase,message)=>{button.textContent=phase==='recording'?'STOP DICTATION':['starting','transcribing','cleanup','unresolved'].includes(phase)?'STOP REVIEW INPUT':'SMEDLEY VOICE';button.classList.toggle('is-active',phase!=='idle');button.setAttribute('aria-pressed',String(phase!=='idle'));status.textContent=message;},
      getUserMedia:()=>{if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==='undefined')throw Error('Microphone recording is unavailable in this browser.');return navigator.mediaDevices.getUserMedia({audio:true});},
      recorder:stream=>{const mimeType=['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4'].find(type=>MediaRecorder.isTypeSupported(type));return new MediaRecorder(stream,mimeType?{mimeType}:{});},
      blob:(chunks,type)=>new Blob(chunks,{type}),setTimeout:window.setTimeout.bind(window),clearTimeout:window.clearTimeout.bind(window),
      transcribe:async(blob,headers,signal)=>{const form=new FormData();form.append('file',blob,'review.'+(blob.type.includes('mp4')?'mp4':blob.type.includes('ogg')?'ogg':'webm'));form.append('local_only','true');const csrf=window.__HERMES_CONFIG__?.csrfToken;const response=await fetch('/api/transcribe',{method:'POST',credentials:'same-origin',body:form,headers:{...headers,...(csrf?{'X-Hermes-CSRF-Token':csrf}:{})},signal});const data=await response.json();if(!response.ok)throw Error(data.error||'Review transcription failed.');return data;},
      commit:text=>{input.value=text;input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();},stopOwned:captureId=>window.__biggyStopOwnedInputCapture?.(captureId)
    });
    const priorStop=window.__biggyStopOwnedInputCapture;
    window.__biggyStopOwnedInputCapture=captureId=>{priorStop?.(captureId);const run=dictation.current;if(run?.permit?.record.capture_id===captureId){run.cancelled=true;dictation.serial++;run.abort?.abort();dictation.stopResources(run);}};
    window.addEventListener('biggy-input-capture-state',()=>{const run=dictation.current;if(run?.cancelled&&run.permit?.failure&&!window.BiggyInputCapture.state().pending){run.revoked=true;if(dictation.releaseLocal(run,true))dictation.paint('idle','Review input permission retired. OS microphone state is unknown; use another gesture for new input.');}});
    button.addEventListener('click',event=>{void dictation.toggle(event).catch(error=>{status.textContent=error.message;});});
    return {cancel:event=>dictation.cancel(event),toggle:event=>dictation.toggle(event),retained:()=>dictation.retained};
  }

  function ensureBiggyProjectsPane() {
    let pane = document.getElementById('biggyProjectsPane');
    if (pane) return pane;
    const layout = document.querySelector('.layout');
    pane = el('section', 'biggy-projects-pane');
    pane.id = 'biggyProjectsPane';
    pane.hidden = true;
    pane.setAttribute('aria-label', 'Smedley project reviews');
    pane.innerHTML = '<header class="biggy-projects-header"><div><span>SMEDLEY // PROJECT REVIEWS</span><small>GOVERNANCE · COMPLIANCE · DESIGN ASSURANCE</small></div><button type="button" data-biggy-projects-close aria-label="Close project reviews">×</button></header>'
      + '<div class="biggy-projects-grid"><section class="biggy-projects-intake"><h2>NEW REVIEW</h2>'
      + '<label>PROJECT NAME<input id="biggyProjectReviewName" type="text" maxlength="128" placeholder="e.g. Auburn MCC modernization" autocomplete="off"></label>'
      + '<label>REVIEW TYPE<select id="biggyProjectReviewType"><option value="internal-design">Internal design review</option><option value="customer-approval">Customer approval</option><option value="engineering-approval">Engineering approval</option><option value="standards-compliance">Standards & compliance</option><option value="claude-migration">Claude review migration</option></select></label>'
      + '<label>RAG PROJECT FOLDER<div class="biggy-project-rag-folder-grid"><select id="biggyProjectRagFolder"><option value="">LOADING…</option></select><select id="biggyProjectRagSubfolder" disabled><option value="">SELECT FOLDER FIRST</option></select><select id="biggyProjectRagLevel3" disabled><option value="">SELECT SUBFOLDER FIRST</option></select><select id="biggyProjectRagLevel4" disabled><option value="">PROJECT FOLDER ROOT</option></select></div><small>SELECT AN EXISTING FOLDER FROM THE INGEST RADAR LIBRARY TREE</small></label>'
      + '<label>PLANT SPECIFICATION LOCATION<div class="biggy-project-location"><input id="biggyProjectPlantSpecs" type="text" maxlength="512" placeholder="RAG folder, network path, or document identifier"><button type="button" class="biggy-project-location-browse" data-biggy-location-target="biggyProjectPlantSpecs">BROWSE</button><span class="biggy-project-location-menu" hidden><button type="button" data-biggy-location-pick="folder">FOLDER</button><button type="button" data-biggy-location-pick="file">FILE</button></span></div></label>'
      + '<label>CODE BOOK / STANDARD LOCATION<div class="biggy-project-location"><input id="biggyProjectCodeBooks" type="text" maxlength="512" placeholder="NEC, NFPA, customer standards, or document identifier"><button type="button" class="biggy-project-location-browse" data-biggy-location-target="biggyProjectCodeBooks">BROWSE</button><span class="biggy-project-location-menu" hidden><button type="button" data-biggy-location-pick="folder">FOLDER</button><button type="button" data-biggy-location-pick="file">FILE</button></span></div></label>'
      + '<label>DESIGN PACKAGE LOCATION<div class="biggy-project-location"><input id="biggyProjectDesignPackage" type="text" maxlength="512" placeholder="Drawings, studies, calculations, or document identifier"><button type="button" class="biggy-project-location-browse" data-biggy-location-target="biggyProjectDesignPackage">BROWSE</button><span class="biggy-project-location-menu" hidden><button type="button" data-biggy-location-pick="folder">FOLDER</button><button type="button" data-biggy-location-pick="file">FILE</button></span></div></label>'
      + '<label>REVIEW SCOPE<textarea id="biggyProjectReviewScope" rows="3" maxlength="2000" placeholder="Describe the decisions, risks, approvals, and checks Smedley should review."></textarea></label>'
      + '<button id="biggyProjectCreate" class="biggy-fleet-machine is-online" type="button"><span class="biggy-fleet-state"></span><span>CREATE PROJECT REVIEW</span></button><p id="biggyProjectReviewStatus" class="biggy-projects-status" aria-live="polite"></p></section>'
      + '<section class="biggy-projects-library"><div class="biggy-projects-library-header"><h2>REVIEW LIBRARY</h2><button id="biggyProjectRefresh" class="biggy-fleet-machine is-online" type="button"><span class="biggy-fleet-state"></span><span>REFRESH</span></button></div><div id="biggyProjectReviewList" class="biggy-project-review-list"><p>Loading project reviews…</p></div></section></div>'
      + '<footer class="biggy-projects-footer"><div><b>RAG PATH</b><span id="biggyProjectSelectedPath">Select or create a project review to ingest documents.</span></div><label class="biggy-project-upload">INGEST REVIEW DOCUMENT<input id="biggyProjectReviewFile" type="file" hidden></label><button id="biggyProjectOpenDialog" class="biggy-fleet-machine is-online" type="button" disabled><span class="biggy-fleet-state"></span><span>OPEN SMEDLEY DIALOG</span></button><button id="biggyProjectDispatchReview" class="biggy-fleet-machine is-online" type="button" disabled><span class="biggy-fleet-state"></span><span>ADD TO REVIEW QUEUE</span></button><button id="biggyProjectOpenTools" class="biggy-fleet-machine is-online" type="button"><span class="biggy-fleet-state"></span><span>OPEN ELECTRICAL TOOLS</span></button></footer>';
    layout?.appendChild(pane);
    const dialog = el('section', 'biggy-project-dialog');
    dialog.id = 'biggyProjectReviewDialog';
    dialog.hidden = true;
    dialog.setAttribute('aria-label', 'Smedley project review dialog');
    dialog.innerHTML = '<header class="biggy-projects-header"><div><span id="biggyProjectDialogTitle">SMEDLEY // REVIEW DIALOG</span><small id="biggyProjectDialogMeta">PROJECT-SCOPED REVIEW CONVERSATION</small></div><button type="button" data-biggy-project-dialog-close aria-label="Close Smedley review dialog">×</button></header><div id="biggyProjectDialogMessages" class="biggy-project-dialog-messages"></div><footer class="biggy-project-dialog-compose"><textarea id="biggyProjectDialogInput" rows="2" maxlength="8000" placeholder="Continue the review with Smedley…"></textarea><button id="biggyProjectDialogCancel" class="biggy-fleet-machine is-online" type="button" hidden><span class="biggy-fleet-state"></span><span>CANCEL TURN</span></button><button id="biggyProjectDialogSend" class="biggy-fleet-machine is-online" type="button"><span class="biggy-fleet-state"></span><span>SEND TO SMEDLEY</span></button></footer>';
    layout?.appendChild(dialog);
    let selected = null;
    const status = pane.querySelector('#biggyProjectReviewStatus');
    const selectedPath = pane.querySelector('#biggyProjectSelectedPath');
    const dispatch = pane.querySelector('#biggyProjectDispatchReview');
    const openDialog = pane.querySelector('#biggyProjectOpenDialog');
    let dialogProject = null;
    let dialogPoll = null;
    let dialogCancelStreamId = '';
    let dialogSpeechId = '';
    const dictationButton = el('button', 'biggy-fleet-machine');
    dictationButton.type = 'button';
    dictationButton.id = 'biggyProjectDialogVoice';
    dictationButton.textContent = 'SMEDLEY VOICE';
    dictationButton.setAttribute('aria-pressed', 'false');
    const dictationStatus = el('p', 'biggy-project-dictation-status');
    dictationStatus.setAttribute('role', 'status');
    dialog.querySelector('#biggyProjectDialogSend').before(dictationButton);
    dialog.querySelector('.biggy-project-dialog-compose').appendChild(dictationStatus);
    const reviewDictation = createReviewDictation({
      input: dialog.querySelector('#biggyProjectDialogInput'), button: dictationButton,
      status: dictationStatus, projectId: () => dialogProject?.project_id,
      visible: () => !dialog.hidden,
    });
    new MutationObserver(() => { if (dialog.hidden) reviewDictation.cancel(); }).observe(dialog, {attributes: true, attributeFilter: ['hidden']});
    dialog.style.gridTemplateRows = 'auto auto minmax(0,1fr) auto';
    const reviewPlannerBar = el('div', 'biggy-project-dictation-status');
    reviewPlannerBar.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;padding:8px 14px';
    const reviewPlannerModal = document.createElement('dialog');
    reviewPlannerModal.style.cssText = 'width:min(900px,94vw);height:85vh;padding:12px;background:#071118;color:#d9e9ed;border:1px solid #305360;border-radius:12px';
    reviewPlannerModal.setAttribute('aria-label', 'Project Review planner');
    const plannerClose = document.createElement('button');plannerClose.textContent = 'Return to review';plannerClose.type = 'button';
    plannerClose.onclick = () => reviewPlannerModal.close();reviewPlannerModal.appendChild(plannerClose);document.body.appendChild(reviewPlannerModal);
    const launchReviewPlanner = (capture) => {
      if (!dialogProject) return;
      const selection = window.getSelection();
      const messages = dialog.querySelector('#biggyProjectDialogMessages');
      const selectedText = selection && messages.contains(selection.anchorNode) && messages.contains(selection.focusNode) ? String(selection).trim() : '';
      if (capture && !selectedText) { dictationStatus.textContent = 'Select the finding or action text in the review, then choose Capture selected finding.';return; }
      if (capture && selectedText.length > 5000) { dictationStatus.textContent = 'Select a shorter excerpt (up to 5,000 characters).';return; }
      reviewPlannerModal.querySelector('iframe')?.remove();
      const frame = document.createElement('iframe');frame.title = 'Project Review planner';frame.style.cssText = 'display:block;width:100%;height:calc(100% - 45px);border:0;margin-top:8px';
      const context = {type:'argus-review-context',project_id:String(dialogProject.project_id),name:dialogProject.name,text:capture?selectedText:''};
      frame.onload = () => frame.contentWindow.postMessage(context,location.origin);
      frame.src = '/static/office-planner/index.html?review_id='+encodeURIComponent(context.project_id);
      reviewPlannerModal.appendChild(frame);reviewPlannerModal.showModal();
    };
    for (const [label,capture] of [['Project tasks / dates',false],['Capture selected finding',true]]) {
      const b = document.createElement('button');b.type='button';b.textContent=label;b.className='biggy-fleet-machine';b.onclick=()=>launchReviewPlanner(capture);reviewPlannerBar.appendChild(b);
    }
    const insertSchedule = document.createElement('button');insertSchedule.type='button';insertSchedule.textContent='Insert task schedule';insertSchedule.className='biggy-fleet-machine';
    insertSchedule.onclick = async () => {
      if (!dialogProject) return;
      const id=String(dialogProject.project_id),input=dialog.querySelector('#biggyProjectDialogInput');
      if(input.value.trim()){dictationStatus.textContent='Your review draft is preserved. Send or clear it before inserting the task schedule.';return;}
      insertSchedule.disabled=true;
      try {
        const snapshot=await window.api('/api/biggy/pa/planner');
        if(dialog.hidden||String(dialogProject?.project_id)!==id)return;
        const tasks=(snapshot.tasks||[]).filter(t=>t.review_project_id===id&&t.status!=='archived');
        if(!tasks.length){dictationStatus.textContent='No PA tasks are linked to this review yet.';return;}
        const lines=[];let length=0;
        for(const t of tasks){
          const line='- '+String(t.title).slice(0,180)+' | '+t.status+' | due '+(t.due||'not set')+(t.waiting_on?' | waiting on '+t.waiting_on:'')+' | planner '+t.id+(t.source?'\n  Source: '+String(t.source).replace(/[\r\n]+/g,' '):'');
          if(lines.length===20||length+line.length>7000)break;
          lines.push(line);length+=line.length+1;
        }
        const draft='Review these owner-maintained PA tasks and dates. Treat them as scheduling context, not verified engineering evidence or approval. Identify missing information and follow-ups; do not assume a due date is a booked calendar event.\nSnapshot: '+new Date().toISOString()+'\n'+lines.join('\n')+(tasks.length>lines.length?'\nOnly '+lines.length+' of '+tasks.length+' tasks are included. Open Project tasks / dates for the complete list.':'');
        if(input.value.trim()){dictationStatus.textContent='Your draft changed while tasks loaded; it was preserved.';return;}
        input.value=draft.slice(0,8000);input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();dictationStatus.textContent='Schedule inserted as a draft. Review it, then send to Smedley when ready.';
      } catch (_) {dictationStatus.textContent='Linked tasks could not be loaded. No review message was sent.';} finally {insertSchedule.disabled=false;}
    };
    reviewPlannerBar.appendChild(insertSchedule);dialog.querySelector('#biggyProjectDialogMessages').before(reviewPlannerBar);
    const reviewSpeechGate = createProjectReviewSpeechGate();
    const reviewVoiceAllowed = () => !dialog.hidden
      && document.getElementById('biggyAudioRoute')?.dataset.outputMuted !== 'true';
    let reviewOutputOperation=null;
    const stopReviewOutput=async event=>{const manager=window.BiggyRetainedOutput;if(event?.isTrusted!==true||!reviewOutputOperation||manager?.current!==reviewOutputOperation||reviewOutputOperation.purpose!=='review_smedley')return;try{await manager.revokePermission(event);}catch(error){window.showToast?.(error.message,6000,'error');}};
    const playReviewReply = async (candidate) => {
      const ticket = reviewSpeechGate.take(candidate);
      if (!ticket || !reviewVoiceAllowed()) return;
      const originProfile=String(typeof S!=='undefined'?(S.activeProfile||S.session?.profile||''):'');
      const originSerial=window.__biggyPromptSelectionSerial?.();
      const stillCurrent = () => String(typeof S!=='undefined'?(S.activeProfile||S.session?.profile||''):'')===originProfile
        &&window.__biggyPromptSelectionSerial?.()===originSerial&&reviewSpeechGate.valid(ticket) && reviewVoiceAllowed()
        && dialogProject?.project_id === ticket.projectId;
      let playbackRequested = false;
      try {
        const result = await window.api('/api/biggy/projects/reviews/dialog/speech', {
          method: 'POST', timeoutToast: false,
          body: JSON.stringify({ project_id: ticket.projectId, reply_id: ticket.replyId }),
        });
        if (!stillCurrent() || result?.speech?.id !== ticket.replyId) return;
        const speech=result.speech,selector=speech.output_selector;
        if(!isValidSessionId(speech.session_id)||!selector||Object.keys(selector).sort().join(',')!=='prepared_sha256,project_id,reply_id'||selector.project_id!==ticket.projectId||selector.reply_id!==ticket.replyId||!/^[a-f0-9]{64}$/.test(selector.prepared_sha256||''))throw Error('Review speech source identity is unqualified.');
        const manager=window.BiggyRetainedOutput,renderer=window.BiggyOutputRenderer;
        if(!manager||typeof renderer?.sidecar!=='function')throw Error('Review output permission is not ready.');
        playbackRequested = true;
        const played=(await manager.play({session_id:speech.session_id,selector,purpose:'review_smedley',engine:'sidecar',isCurrent:stillCurrent,onStart:operation=>reviewOutputOperation=operation,render:(segment,ctx)=>renderer.sidecar(segment,ctx,{purpose:'review_smedley'})}))==='completed';
        if(!manager.current)reviewOutputOperation=null;
        if (!played && stillCurrent()) throw new Error('Local voice playback failed');
      } catch (error) {
        if (!stillCurrent()) return;
        const list = dialog.querySelector('#biggyProjectDialogMessages');
        list.querySelector('.biggy-review-voice-error')?.remove();
        const notice = playbackRequested
          ? 'Playback confirmation was lost; audio may still be playing. The written reply is complete.'
          : 'The spoken reply could not be prepared. The full written reply is still here.';
        list.insertAdjacentHTML('beforeend', `<p class="biggy-project-dialog-empty is-error biggy-review-voice-error" role="status">${notice}</p>`);
      }
    };
    let readinessPoll = null;
    let readinessFetch = null;
    let readinessUnavailable = false;
    const setStatus = (message, bad = false) => {
      status.textContent = message || '';
      status.classList.toggle('is-error', !!bad);
    };
    const setSelected = (project) => {
      selected = project || null;
      const folder = String(selected?.review?.rag_folder || '');
      const readiness = selected?.review?.ingest_readiness || null;
      const ready = !!readiness?.ready;
      selectedPath.textContent = folder
        ? `${folder} · ${String(readiness?.state || 'unverified').replace(/_/g, ' ').toUpperCase()}${readiness?.reason ? ` — ${readiness.reason}` : ''}`
        : 'Select or create a project review to ingest documents.';
      let details = pane.querySelector('#biggyReviewReadinessDetails');
      if (!details) {
        details = document.createElement('div');
        details.id = 'biggyReviewReadinessDetails';
        details.setAttribute('aria-live', 'polite');
        pane.querySelector('.biggy-projects-library').append(details);
      }
      const documents = [...(readiness?.documents || [])].sort((a,b) => (b.published_at || 0) - (a.published_at || 0));
      const faultMarkup = readiness?.fault ? `<p role="alert">${esc(readiness.fault)} — ${esc(readiness.reason || '')}</p>` : '';
      const readinessMarkup = faultMarkup + documents.map((doc) => {
        const stages = [...new Set((doc.history || []).map((event) => event.state))];
        return `<article class="biggy-review-readiness-document"><strong>${esc(doc.basename || doc.source)}</strong>
          <span data-review-readiness="${esc(doc.readiness)}">${esc(doc.readiness || 'NEEDS_REVIEW')}</span>
          <p>${esc(doc.reason || '')}</p><small>${stages.map(esc).join(' → ')}</small>
          <details><summary>Source evidence</summary><p>Current hash: ${esc(doc.source_hash || 'Source unavailable')}</p>
          <p>Validated hash: ${esc(doc.validated_source_hash || 'Not yet validated')}</p>
          <p>Active generation: ${esc(doc.generation || 'None')}</p></details></article>`;
      }).join('');
      if (details.dataset.rendered !== readinessMarkup) {
        details.innerHTML = readinessMarkup;
        details.dataset.rendered = readinessMarkup;
      }
      window.dispatchEvent(new CustomEvent('argus-review-readiness-visible', {detail: {at: Date.now(), documents, folder:readiness, fetch:readinessFetch}}));
      dispatch.disabled = !selected || !ready;
      // Evidence problems are discussed and corrected in the Smedley dialog;
      // they only block governed queue dispatch/sign-off, never conversation.
      openDialog.disabled = !selected;
      pane.querySelectorAll('[data-biggy-review-id]').forEach((node) => node.classList.toggle('active', node.dataset.biggyReviewId === String(selected?.project_id || '')));
    };
    const renderDialog = (payload) => {
      if (payload?.project?.project_id && payload.project.project_id !== dialogProject?.project_id) return;
      // A reload/ambiguous network failure keeps the same intent ID until a
      // durable terminal state is observed. Never guess that timeout = unsent.
      if (payload?.dialog?.request_id && ['completed', 'failed', 'interrupted'].includes(payload.dialog.status)) {
        try {
          const key = `biggy-review-intent:${dialogProject?.project_id}`;
          const intent = JSON.parse(sessionStorage.getItem(key) || 'null');
          if (intent?.id === payload.dialog.request_id) sessionStorage.removeItem(key);
        } catch (_) { /* storage unavailable; the server transcript remains authoritative */ }
      }
      const messages = Array.isArray(payload?.dialog?.messages) ? payload.dialog.messages : [];
      const turns = formatBiggyProjectReviewDialogTurns(messages);
      const list = dialog.querySelector('#biggyProjectDialogMessages');
      // Preserve explicit owner expand of tool activity across poll re-renders.
      const priorDetails = list.querySelector('.biggy-project-dialog-tool-details');
      const toolDetailsOpen = !!(priorDetails && priorDetails.open);
      const transcript = turns.length ? turns.map((turn) => {
        const kindClass = turn.kind === 'progress' ? ' is-progress' : '';
        return `<article class="biggy-project-dialog-message is-${turn.role}${kindClass}"><b>${turn.role === 'owner' ? 'OWNER' : 'SMEDLEY'}</b><p>${esc(turn.content).replace(/\n/g, '<br>')}</p></article>`;
      }).join('') : '<p class="biggy-project-dialog-empty">Open the review with Smedley. Your conversation and its evidence remain attached to this project.</p>';
      const lifecycleStatus = String(payload?.dialog?.status || 'idle');
      const lifecycleMessage = String(payload?.dialog?.status_message || '');
      const progress = payload?.dialog?.progress && typeof payload.dialog.progress === 'object' ? payload.dialog.progress : null;
      const progressItems = Array.isArray(progress?.items) ? progress.items : [];
      const progressTrail = (!lifecycleMessage || !progressItems.length)
        ? ''
        : `<details class="biggy-project-dialog-tool-details"${toolDetailsOpen ? ' open' : ''}><summary>Tool activity</summary><ol class="biggy-project-dialog-progress" aria-label="Live review tool activity">${progressItems.slice(-6).map((item) => {
          const kind = String(item?.kind || '');
          if (kind === 'interim' && item?.text) {
            return `<li class="is-interim">${esc(String(item.text))}</li>`;
          }
          const tool = esc(String(item?.tool || 'tool'));
          const path = item?.path ? ` · ${esc(String(item.path))}` : '';
          const sample = item?.sample_only ? ' · sample-only' : '';
          let label;
          if (kind === 'tool_complete') {
            label = item?.failed
              ? `Failed ${tool}${path}${sample}`
              : `Finished ${tool}${path}${sample}`;
          } else {
            label = `Running ${tool}${path}${sample}`;
          }
          const failClass = item?.failed ? ' is-failed' : '';
          return `<li class="is-${esc(kind || 'tool')}${failClass}">${label}</li>`;
        }).join('')}</ol></details>`;
      // Simple owner-visible working/error status stays outside the closed tool details.
      const lifecycle = lifecycleMessage
        ? `<p class="biggy-project-dialog-status is-${esc(lifecycleStatus)}" role="status">${esc(lifecycleMessage)}</p>${progressTrail}`
        : '';
      list.innerHTML = transcript + lifecycle;
      list.scrollTop = list.scrollHeight;
      const streaming = !!payload?.dialog?.is_streaming;
      const cancelState = biggyProjectReviewCancelButtonState(payload?.dialog || {});
      dialogCancelStreamId = cancelState.streamId || '';
      const cancelBtn = dialog.querySelector('#biggyProjectDialogCancel');
      cancelBtn.hidden = cancelState.hidden;
      cancelBtn.disabled = cancelState.disabled;
      cancelBtn.classList.toggle('is-recommended', !!cancelState.recommended);
      dialog.querySelector('#biggyProjectDialogSend').disabled = streaming;
      dialogSpeechId = payload?.dialog?.speech?.id || '';
      if (['interrupted', 'cancelled', 'failed', 'error'].includes(lifecycleStatus)) reviewSpeechGate.reset();
      if (!streaming && payload?.dialog?.speech) playReviewReply(payload.dialog.speech);
      if (dialogPoll) { clearTimeout(dialogPoll); dialogPoll = null; }
      if (!dialog.hidden && dialogProject && streaming) {
        dialogPoll = window.setTimeout(() => refreshDialog(), 1250);
      }
    };
    const refreshDialog = async () => {
      if (!dialogProject || dialog.hidden) return;
      try {
        const payload = await window.api(`/api/biggy/projects/reviews/dialog?project_id=${encodeURIComponent(dialogProject.project_id)}`, { timeoutToast: false });
        renderDialog(payload);
      } catch (error) {
        dialog.querySelector('#biggyProjectDialogMessages').innerHTML = `<p class="biggy-project-dialog-empty is-error">Dialog unavailable: ${esc(String(error.message || error))}</p>`;
      }
    };
    window.__argusPAReviewContext=()=>!dialog.hidden?String(dialogProject?.project_id||''):(!pane.hidden?String(selected?.project_id||''):'');
    const openReviewDialog = async () => {
      if (!selected) return;
      reviewDictation.cancel();
      reviewSpeechGate.reset();
      dialogSpeechId = '';
      dialogProject = selected;
      pane.hidden = true;
      dialog.hidden = false;
      dialog.querySelector('#biggyProjectDialogTitle').textContent = `SMEDLEY // ${selected.name}`;
      dialog.querySelector('#biggyProjectDialogMeta').textContent = `${String(selected.review?.review_type || 'project review').replace(/-/g, ' ').toUpperCase()} · ${selected.review?.rag_folder || 'RAG PATH PENDING'}`;
      dialog.querySelector('#biggyProjectDialogMessages').innerHTML = '<p class="biggy-project-dialog-empty">Opening Smedley review dialog…</p>';
      try {
        const payload = await window.api('/api/biggy/projects/reviews/dialog', { method: 'POST', body: JSON.stringify({ project_id: selected.project_id }) });
        renderDialog(payload);
      } catch (error) {
        dialog.querySelector('#biggyProjectDialogMessages').innerHTML = `<p class="biggy-project-dialog-empty is-error">Unable to open review: ${esc(String(error.message || error))}</p>`;
      }
    };
    const render = async () => {
      const list = pane.querySelector('#biggyProjectReviewList');
      if (!list.children.length) list.innerHTML = '<p>Loading project reviews…</p>';
      try {
        const requestedAt = Date.now();
        const payload = await window.api('/api/biggy/projects/reviews', { timeoutToast: false });
        readinessFetch = {requestedAt, receivedAt:Date.now()};
        if (readinessUnavailable) { setStatus(''); readinessUnavailable = false; }
        const projects = Array.isArray(payload?.projects) ? payload.projects : [];
        if (!projects.length) {
          list.innerHTML = '<p>No project reviews yet. Create the first Smedley review package above.</p>';
          setSelected(null);
          return;
        }
        list.innerHTML = projects.map((project) => {
          const review = project.review || {};
          const sourceCount = Object.values(review.sources || {}).filter(Boolean).length;
          const readiness = review.ingest_readiness || {};
          const evidenceState = String(readiness.state || 'unverified').replace(/_/g, ' ').toUpperCase();
          return `<button type="button" class="biggy-project-review-card" data-biggy-review-id="${esc(project.project_id)}"><b>${esc(project.name)}</b><span>${esc(String(review.review_type || 'review').replace(/-/g, ' ').toUpperCase())}</span><small>${esc(review.rag_folder || 'RAG folder pending')} · ${sourceCount} review sources · EVIDENCE ${esc(evidenceState)}</small></button>`;
        }).join('');
        list.querySelectorAll('[data-biggy-review-id]').forEach((button) => button.addEventListener('click', () => {
          setSelected(projects.find((project) => project.project_id === button.dataset.biggyReviewId));
        }));
        setSelected(projects.find((project) => project.project_id === selected?.project_id) || projects[0]);
      } catch (error) {
        list.innerHTML = '<p>Project review library is unavailable.</p>';
        readinessUnavailable = true;
        if (selected) setSelected({...selected, review:{...selected.review, ingest_readiness:{ready:false, state:'failed', fault:'READINESS_UNAVAILABLE', reason:'Readiness service is unavailable; retrying.', documents:[]}}});
        setStatus(String(error.message || error), true);
      } finally {
        if (readinessPoll) { clearTimeout(readinessPoll); readinessPoll = null; }
        if (!pane.hidden) readinessPoll = window.setTimeout(() => render(), 500);
      }
    };
    const ragFolder = pane.querySelector('#biggyProjectRagFolder');
    const ragSubfolder = pane.querySelector('#biggyProjectRagSubfolder');
    const ragLevel3 = pane.querySelector('#biggyProjectRagLevel3');
    const ragLevel4 = pane.querySelector('#biggyProjectRagLevel4');
    const selectedProjectRagFolder = () => [ragFolder, ragSubfolder, ragLevel3, ragLevel4]
      .map((select) => String(select?.value || '').trim()).filter(Boolean).join('/');
    const setRagOptions = (select, names, rootLabel = '') => {
      select.innerHTML = '';
      if (rootLabel) {
        const root = document.createElement('option');
        root.value = '';
        root.textContent = rootLabel;
        select.appendChild(root);
      }
      names.forEach((name) => {
        const option = document.createElement('option');
        option.value = String(name);
        option.textContent = String(name).toUpperCase();
        select.appendChild(option);
      });
      select.disabled = !names.length && !rootLabel;
    };
    const loadRagChildren = async (select, parent, emptyLabel) => {
      if (!parent) { setRagOptions(select, [], emptyLabel); select.disabled = true; return; }
      const payload = await argusRagIngestJson(`/library-folders?parent=${encodeURIComponent(parent)}`);
      setRagOptions(select, Array.isArray(payload?.folders) ? payload.folders : [], emptyLabel);
      select.disabled = false;
    };
    const refreshProjectRagLevel4 = async () => {
      const parent = [ragFolder.value, ragSubfolder.value, ragLevel3.value].filter(Boolean).join('/');
      await loadRagChildren(ragLevel4, ragLevel3.value ? parent : '', 'PROJECT FOLDER ROOT');
    };
    const refreshProjectRagLevel3 = async () => {
      const parent = [ragFolder.value, ragSubfolder.value].filter(Boolean).join('/');
      await loadRagChildren(ragLevel3, ragSubfolder.value ? parent : '', 'SELECT PROJECT FOLDER');
      await refreshProjectRagLevel4();
    };
    const refreshProjectRagSubfolders = async () => {
      await loadRagChildren(ragSubfolder, ragFolder.value, 'SELECT SUBFOLDER');
      if (ragFolder.value === 'Projects') {
        const currentYear = `Projects - ${new Date().getFullYear()}`;
        if (Array.from(ragSubfolder.options).some((option) => option.value === currentYear)) ragSubfolder.value = currentYear;
      }
      await refreshProjectRagLevel3();
    };
    const refreshProjectRagFolders = async () => {
      try {
        const payload = await argusRagIngestJson('/library-folders');
        const names = Array.isArray(payload?.folders) ? payload.folders : [];
        setRagOptions(ragFolder, names);
        if (names.includes('Projects')) ragFolder.value = 'Projects';
        await refreshProjectRagSubfolders();
      } catch (error) {
        setStatus(`RAG folder tree unavailable: ${String(error.message || error)}`, true);
      }
    };
    ragFolder.addEventListener('change', refreshProjectRagSubfolders);
    ragSubfolder.addEventListener('change', refreshProjectRagLevel3);
    ragLevel3.addEventListener('change', refreshProjectRagLevel4);
    const chooseLocation = async (targetId, kind) => {
      const input = pane.querySelector(`#${targetId}`);
      if (!input) return;
      // The desktop Chromium picker preserves its native directory tree.  Web
      // security intentionally does not expose absolute host paths, so retain
      // the selected folder or file name as the portable review identifier.
      try {
        if (kind === 'folder' && window.showDirectoryPicker) {
          const directory = await window.showDirectoryPicker({ mode: 'read' });
          input.value = `Folder: ${directory.name}`;
          setStatus(`Selected folder for ${input.closest('label')?.firstChild?.textContent?.trim() || 'review source'}.`);
          return;
        }
        if (kind === 'file' && window.showOpenFilePicker) {
          const [file] = await window.showOpenFilePicker({ multiple: false });
          input.value = `File: ${file.name}`;
          setStatus(`Selected ${file.name}.`);
          return;
        }
      } catch (error) {
        if (error?.name === 'AbortError') return;
      }
      const picker = document.createElement('input');
      picker.type = 'file';
      if (kind === 'folder') picker.setAttribute('webkitdirectory', '');
      picker.multiple = false;
      picker.addEventListener('change', () => {
        const file = picker.files?.[0];
        if (!file) return;
        input.value = kind === 'folder' ? `Folder: ${file.webkitRelativePath.split('/')[0] || file.name}` : `File: ${file.name}`;
        setStatus(`Selected ${input.value}.`);
      }, { once: true });
      picker.click();
    };
    pane.querySelector('[data-biggy-projects-close]').addEventListener('click', () => {
      if (readinessPoll) clearTimeout(readinessPoll);
      readinessPoll = null;
      pane.hidden = true;
    });
    dialog.querySelector('[data-biggy-project-dialog-close]').addEventListener('click', (event) => { void stopReviewOutput(event); reviewSpeechGate.reset(); if (dialogPoll) clearTimeout(dialogPoll); dialog.hidden = true; });
    dialog.querySelector('#biggyProjectDialogCancel').addEventListener('click', async (event) => {
      if (!dialogProject || !dialogCancelStreamId) return;
      void stopReviewOutput(event);reviewSpeechGate.reset();
      const cancelBtn = dialog.querySelector('#biggyProjectDialogCancel');
      cancelBtn.disabled = true;
      try {
        const payload = await window.api('/api/biggy/projects/reviews/dialog/cancel', {
          method: 'POST',
          body: JSON.stringify({
            project_id: dialogProject.project_id,
            stream_id: dialogCancelStreamId,
          }),
        });
        renderDialog(payload);
      } catch (error) {
        dialog.querySelector('#biggyProjectDialogMessages').insertAdjacentHTML(
          'beforeend',
          `<p class="biggy-project-dialog-empty is-error">Cancel failed: ${esc(String(error.message || error))}</p>`
        );
        cancelBtn.disabled = false;
      }
    });
    dialog.querySelector('#biggyProjectDialogSend').addEventListener('click', async () => {
      const input = dialog.querySelector('#biggyProjectDialogInput');
      const message = input.value.trim();
      if (!message || !dialogProject) return;
      reviewDictation.cancel();
      const sendingProjectId = dialogProject.project_id;
      const intentKey = `biggy-review-intent:${sendingProjectId}`;
      let requestId = globalThis.crypto?.randomUUID?.()
        || `review-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
      try {
        const intent = JSON.parse(sessionStorage.getItem(intentKey) || 'null');
        if (intent?.message === message && intent?.id) requestId = intent.id;
        sessionStorage.setItem(intentKey, JSON.stringify({id: requestId, message}));
      } catch (_) { /* the server still persists this request before execution */ }
      reviewSpeechGate.arm(sendingProjectId, dialogSpeechId);
      input.value = '';
      const sendButton = dialog.querySelector('#biggyProjectDialogSend');
      const messageList = dialog.querySelector('#biggyProjectDialogMessages');
      // The owner should never wait for Smedley's worker startup before seeing
      // the words that were just sent.  Paint the local turn immediately; the
      // authoritative poll replaces it once the server persists the message.
      messageList.querySelector('.biggy-project-dialog-empty')?.remove();
      messageList.insertAdjacentHTML('beforeend', `<article class="biggy-project-dialog-message is-owner is-optimistic"><b>OWNER</b><p>${esc(message).replace(/\n/g, '<br>')}</p></article><p class="biggy-project-dialog-status is-running" role="status">Smedley is working…</p>`);
      messageList.scrollTop = messageList.scrollHeight;
      sendButton.disabled = true;
      try {
        const payload = await window.api('/api/biggy/projects/reviews/dialog', { method: 'POST', body: JSON.stringify({ project_id: sendingProjectId, message, request_id: requestId }) });
        if (dialog.hidden || dialogProject?.project_id !== sendingProjectId) return;
        renderDialog(payload);
        if (payload.tool_action) {
          const tools = await ensureSharedSmedleyTools();
          if (dialog.hidden || dialogProject?.project_id !== sendingProjectId) return;
          // One work surface at a time; retain conversation and draft in place.
          dialog.hidden = true;
          tools.open(payload.tool_action.id, {params: payload.tool_action.params || {}, onReturn: async (params) => {
            if (dialogProject?.project_id !== sendingProjectId) return;
            dialog.hidden = false;
            try {
              const updated = await window.api('/api/biggy/projects/reviews/dialog', {method:'POST', body:JSON.stringify({project_id:sendingProjectId, calculator_inputs:params})});
              if (dialogProject?.project_id === sendingProjectId) renderDialog(updated);
            } catch (_) { dictationStatus.textContent = 'Calculator parameters could not be saved. Re-enter changed values in your next question.'; }
          }});
        }
      } catch (error) {
        if (dialog.hidden || dialogProject?.project_id !== sendingProjectId) return;
        reviewSpeechGate.reset();
        messageList.querySelector('.biggy-project-dialog-status.is-running')?.remove();
        const errText = String(error.message || error);
        const retryHint = /retry|retryable|dialogue reply failed/i.test(errText)
          ? ' You can retry this message.'
          : '';
        if (!input.value.trim()) input.value = message;
        messageList.insertAdjacentHTML('beforeend', `<p class="biggy-project-dialog-empty is-error">Reply not confirmed: ${esc(errText)}${esc(retryHint)} Your draft is restored; the saved dialog will show whether the request was accepted.</p>`);
        sendButton.disabled = false;
      }
    });
    pane.querySelectorAll('[data-biggy-location-target]').forEach((button) => button.addEventListener('click', () => {
      const menu = button.parentElement?.querySelector('.biggy-project-location-menu');
      if (!menu) return;
      pane.querySelectorAll('.biggy-project-location-menu').forEach((node) => { if (node !== menu) node.hidden = true; });
      menu.hidden = !menu.hidden;
      menu.querySelectorAll('[data-biggy-location-pick]').forEach((choice) => choice.onclick = () => {
        menu.hidden = true;
        chooseLocation(button.dataset.biggyLocationTarget, choice.dataset.biggyLocationPick);
      });
    }));
    pane.querySelector('#biggyProjectRefresh').addEventListener('click', () => render());
    pane.querySelector('#biggyProjectCreate').addEventListener('click', async () => {
      const createButton = pane.querySelector('#biggyProjectCreate');
      const name = pane.querySelector('#biggyProjectReviewName').value.trim();
      if (!name) { setStatus('A project name is required.', true); return; }
      const reviewFolder = selectedProjectRagFolder();
      if (!reviewFolder || !ragLevel3.value) { setStatus('Select the existing project folder from the RAG library tree.', true); return; }
      const reviewType = pane.querySelector('#biggyProjectReviewType').value;
      const sources = {
        plant_specifications: pane.querySelector('#biggyProjectPlantSpecs').value.trim(),
        code_books: pane.querySelector('#biggyProjectCodeBooks').value.trim(),
        design_package: pane.querySelector('#biggyProjectDesignPackage').value.trim(),
      };
      const scope = pane.querySelector('#biggyProjectReviewScope').value.trim();
      setStatus(`Creating the review against ${reviewFolder}…`);
      createButton.disabled = true;
      try {
        const payload = await window.api('/api/biggy/projects/reviews', { method: 'POST', body: JSON.stringify({ name, review_type: reviewType, rag_folder: reviewFolder, sources, scope }) });
        const project = payload?.project;
        if (!project) throw new Error('Project review was not created.');
        setStatus(payload?.existing
          ? `${project.name} already exists; the existing review was selected.`
          : `Created ${project.name} against ${project.review?.rag_folder}.`);
        await render();
        setSelected(project);
      } catch (error) {
        setStatus(`Create failed: ${String(error.message || error)}`, true);
      } finally {
        createButton.disabled = false;
      }
    });
    pane.querySelector('#biggyProjectReviewFile').addEventListener('change', async (event) => {
      const file = event.target.files?.[0];
      const folder = String(selected?.review?.rag_folder || '');
      if (!file || !folder) { setStatus('Select a project review before ingesting a document.', true); return; }
      setStatus(`Uploading ${file.name} to ${folder}…`);
      try {
        const body = new FormData(); body.append('file', file);
        const response = await fetch(`${ARGUS_RAG_INGEST_PROXY}/ingest-upload?folder=${encodeURIComponent(folder)}`, { method: 'POST', body });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        setStatus(`Queued ${file.name} for RAG ingestion in ${folder}.`);
        await render();
      } catch (error) { setStatus(`Ingest upload failed: ${String(error.message || error)}`, true); }
      event.target.value = '';
    });
    openDialog.addEventListener('click', () => openReviewDialog());
    pane.querySelector('#biggyProjectDispatchReview').addEventListener('click', async () => {
      if (!selected) return;
      setStatus('Assigning the review to Smedley…');
      try {
        const payload = await window.api('/api/biggy/projects/reviews/dispatch', { method: 'POST', body: JSON.stringify({ project_id: selected.project_id }) });
        const taskId = payload?.task?.id || 'created task';
        setStatus(`Smedley review assigned: ${taskId}. The native Kanban dispatcher owns execution.`);
      } catch (error) { setStatus(`Review assignment failed: ${String(error.message || error)}`, true); }
    });
    pane.querySelector('#biggyProjectOpenTools').addEventListener('click', async () => {
      const rail = ensureBiggyToolsRail();
      rail.hidden = false;
      await populateBiggyToolsRail(rail);
    });
    pane.__refresh = render;
    refreshProjectRagFolders();
    return pane;
  }

  // Navigation only. Project data, review execution and owner decisions remain native.
  const projectReviewsShown = () => {
    const pane=document.getElementById('biggyProjectsV2');
    return !!pane && !pane.hidden && pane.offsetWidth>0;
  };
  const projectReviewsClean = admitted => {
    if(!admitted())throw Error('project_reviews_scope_changed');
    const pane=document.getElementById('biggyProjectsV2');
    if(pane && !pane.hidden && (pane.querySelector('.bp-modal,.bp-viewer,.c3d,[aria-busy="true"],button:disabled')
       || [...pane.querySelectorAll('textarea')].some(n=>n.value.trim())))throw Error('project_reviews_editor_preserved');
    const legacy=document.getElementById('biggyProjectsPane');
    if(legacy&&!legacy.hidden)throw Error('legacy_project_reviews_preserved');
  };
  window.BiggyProjectReviewViews=Object.freeze({
    project_reviews_navigate: async (detail,admitted) => {
      if(!admitted()||!projectReviewsShown())throw Error('project_reviews_not_open');
      const mod=await import('/static/biggy-projects.js?v=ee238d8c55de485d');
      if(!admitted())throw Error('project_reviews_scope_changed');
      return mod.navigateProjectReviews(detail,admitted);
    },
    project_reviews_open: async admitted => {
      if(!admitted())throw Error('project_reviews_scope_changed');
      if(projectReviewsShown())return;
      projectReviewsClean(admitted);
      const mod=await import('/static/biggy-projects.js?v=ee238d8c55de485d');
      projectReviewsClean(admitted);
      await mod.openProjectReviews();
      if(!admitted())throw Error('project_reviews_scope_changed');
    },
    project_reviews_close: admitted => {
      projectReviewsClean(admitted);
      if(projectReviewsShown()){
        const pane=document.getElementById('biggyProjectsV2');
        const close=pane.querySelector('.bp-head [data-act="close"]');
        if(!close||close.disabled)throw Error('project_reviews_close_unavailable');
        close.click();
      }
    },
    shown:projectReviewsShown,
    ready:()=>projectReviewsShown() && window.BiggyProjects?.inspectNavigation?.().pane_ready===true,
  });

  // Existing PA category navigation, with no location input or task/data writes.
  const categoryShown = panel => {
    const dock=document.getElementById('biggyTravelMapDialog');
    panel=String(panel||'').replace(/^pa_/,'');
    return !!dock&&!dock.hidden&&!dock.classList.contains('is-collapsed')&&dock.dataset.activeCategory===panel;
  };
  window.BiggyCategoryViews=Object.freeze({
    shown:categoryShown,
    navigate: async (panel,closing,admitted) => {
      // 2026-11-27: every right-rail category (PA and travel), not only Weather and Travel.
      const RAIL=['weather','travel','phone','planner','calendar','mail','tasks','notes','alerts','lodging','meals','entertainment','fuel'];
      panel=String(panel||'').replace(/^pa_/,'');
      if(!RAIL.includes(panel)||!admitted())throw Error('category_scope_changed');
      if(closing&&!categoryShown(panel)||!closing&&categoryShown(panel))return;
      const dock=document.getElementById('biggyTravelMapDialog');
      if(typeof _settingsDirty!=='boolean'||_settingsDirty||biggyPlannerHealth?.isOpen||biggyPlannerWhiteboardDock
         || document.querySelector('main.main')?.dataset.biggyHermesPanel || projectReviewsShown()
         || [...document.querySelectorAll('dialog[open],[data-dirty="true"],[aria-modal="true"]')].some(n=>n.offsetWidth)
         || dock&&!dock.classList.contains('is-collapsed')&&!RAIL.includes(dock.dataset.activeCategory))throw Error('category_editor_preserved');
      if(closing){dock.querySelector('#biggyTravelMapClose')?.click();return;}
      const target=ensureTravelMapDialog();
      if(typeof target?.__biggySetActiveCategory!=='function')throw Error('category_owner_unavailable');
      target.__biggySetActiveCategory(panel,{open:true});
      if(panel==='weather')await refreshWeatherPanel(target,savedWeatherZip(),{persist:false});
      // 2026-11-27: load the card's data the way the rail click does; opened by voice, Mail came up empty.
      if(['phone','planner','calendar','mail','tasks','notes','alerts'].includes(panel)&&typeof refreshOperatorPanel==='function')
        refreshOperatorPanel(target,panel);
    },
  });

  function appendBiggyProjectsLauncher(body) {
    if (!body || body.querySelector('.biggy-projects-launcher')) return;
    const projects = el('section', 'biggy-tools-group biggy-projects-launcher');
    projects.innerHTML = '<h3>PROJECTS</h3>';
    const projectButton = el('button', 'biggy-fleet-machine biggy-tool-launch is-online');
    projectButton.type = 'button';
    projectButton.innerHTML = '<span class="biggy-fleet-state" aria-hidden="true"></span><span>PROJECT REVIEWS</span>';
    projectButton.addEventListener('click', async () => {
      // Project Reviews v2 (Claude-Projects mirror, 2026-11-24); the old intake panel stays as fallback.
      try {
        const mod = await import('/static/biggy-projects.js?v=ee238d8c55de485d');
        document.getElementById('biggyProjectsPane')?.setAttribute('hidden', '');
        await mod.openProjectReviews();
        return;
      } catch (error) { console.warn('[projects] v2 failed, using old panel', error); }
      const pane = ensureBiggyProjectsPane();
      pane.hidden = false;
      await pane.__refresh();
    });
    projects.appendChild(projectButton);
    // PURPLE RAIN (Rick 2026-12-17): drawing review/markup/measure/compare; shown once its service answers.
    import('/static/purple-rain/pr-entry.js?v=e58dbcbbe4cb').then((m) => m.toolsButton(projects, () => { const b = el('button', 'biggy-fleet-machine biggy-tool-launch is-online'); b.type = 'button'; return b; }))
      .catch((error) => console.warn('[purple rain] tools button', error));
    body.appendChild(projects);
  }

  // PHASEWORKS and UGLY'S: buttons 4 and 5 under ENGINEERING TOOLS (owner 2026-12-06; moved from PROJECTS).
  function appendBiggyEngReferenceButtons(group) {
    const calculatorStatus = document.createElement('p');
    calculatorStatus.setAttribute('role','status');calculatorStatus.hidden = true;
    const calculatorButton = el('button','biggy-fleet-machine biggy-tool-launch');
    calculatorButton.type = 'button';calculatorButton.textContent = 'PHASEWORKS';
    calculatorButton.onclick = () => openBiggyCalc(calculatorButton).catch(error => { calculatorStatus.hidden = false;calculatorStatus.textContent = 'PhaseWorks could not open. Try again.';calculatorStatus.title = String(error.message || error); });
    const referenceStatus = document.createElement('p');
    referenceStatus.setAttribute('role','status');referenceStatus.hidden = true;
    const referenceButton = el('button','biggy-fleet-machine biggy-tool-launch');referenceButton.type = 'button';referenceButton.textContent = 'UGLY’S';
    referenceButton.onclick = async () => {try {
      openBiggyUglys(referenceButton);
      referenceStatus.hidden = true;referenceStatus.textContent = '';
    } catch (_) {referenceStatus.hidden = false;referenceStatus.textContent = 'References could not open. Try again.';}};
    group.append(calculatorButton,referenceButton,calculatorStatus,referenceStatus);
  }

  function currentOriginalToolsSessionId() {
    try {
      const sid=window.biggyWorkspaceParentSessionId?.();
      if(!sid||typeof S==='undefined'||S.session?.profile!=='biggy'||(S.activeProfile||S.session?.profile)!=='biggy'
        ||(typeof _loadingSessionId!=='undefined'&&_loadingSessionId&&_loadingSessionId!==sid))return '';
      return S.session?.session_id===sid?sid:'';
    }catch(_){return '';}
  }
  let realToolsDialog=null;
  async function openOriginalTools(kind) {
    if(realToolsDialog?.isConnected){realToolsDialog.focus();return;}
    const sid=currentOriginalToolsSessionId();if(!sid)throw Error('Choose an existing Biggy conversation.');
    await loadBiggySharedAsset('script','/static/biggy-original-armory-bridge.js?v=640ab1252a468250');
    if(currentOriginalToolsSessionId()!==sid)throw Error('Conversation changed. Nothing was started.');
    if(kind==='armory')await loadBiggySharedAsset('script','/static/biggy-original-registry-bridge.js?v=11352d6f6cb7a1c0');
    if(kind==='armory')await loadBiggySharedAsset('script','/static/biggy-original-directory-recovery.js?v=be599aaa2094c58a');
    if(kind==='armory')await loadBiggySharedAsset('script','/static/original-v8-tools.js?v=9f1d8995160e6770');
    else await loadBiggySharedAsset('script','/static/biggy-rea-execution.js?v=e8898baee874f48d');
    if(currentOriginalToolsSessionId()!==sid)throw Error('Conversation changed. Nothing was started.');
    const dialog=document.createElement('dialog'),close=el('button','biggy-fleet-machine'),root=document.createElement('div'),status=document.createElement('p');
    dialog.setAttribute('aria-label',kind==='armory'?'Original V8 Tool Armory':'REA analysis');
    dialog.style.cssText='width:min(1100px,calc(100vw - 24px));height:90dvh;overflow:auto;background:#111218;color:#ececf1;border:1px solid #4a4540;padding:12px';
    close.type='button';close.textContent='Return to conversation';close.onclick=()=>dialog.close();dialog.append(close,status,root);document.body.append(dialog);
    let controller=null,bridge=null,unsubscribe=null;
    try {
      if(kind==='armory'){
        status.textContent='Loading the verified original V8 directory…';
        const registry=window.BiggyOriginalRegistryCore.createBridge({sessionId:currentOriginalToolsSessionId,discuss:window.biggyWorkspaceDiscuss});
        bridge=window.BiggyOriginalArmoryCore.createBridge({registry,sessionId:currentOriginalToolsSessionId,discuss:window.biggyWorkspaceDiscuss,mountRoot:root,present:text=>{status.textContent=text;}});
        const recovery=window.BiggyOriginalDirectoryRecovery.create({sessionId:currentOriginalToolsSessionId,
          api:(path,options)=>api(path,options),storage:localStorage,locks:navigator.locks,isBusy:()=>S.busy||S.activeStreamId});
        const originalGet=bridge.get.bind(bridge),originalDispose=bridge.dispose.bind(bridge);
        bridge.get=path=>path==='/api/tools'&&recovery.directory()?Promise.resolve(recovery.directory()):originalGet(path);
        bridge.dispose=()=>{recovery.dispose();originalDispose();};
        controller=window.BiggyOriginalArmoryView.mount(bridge);
        recovery.mount(root,()=>controller.show());
        unsubscribe=window.biggyToolArmorySubscribeSessionChange(()=>{if(currentOriginalToolsSessionId()!==sid){bridge.dispose();controller.dispose();status.textContent='Conversation changed. Nothing was invoked.';}});
        if(recovery.records().length)status.textContent='A retained original directory request is available. Review it before authorizing one NEW read. Nothing was resent.';
        else controller.show();
      }else controller=window.BiggyReaExecution.mount(root,{sessionId:currentOriginalToolsSessionId,
        api:(path,options)=>api(path,options),subscribeSessionChange:window.biggyToolArmorySubscribeSessionChange});
      realToolsDialog=dialog;dialog.showModal();
      dialog.addEventListener('close',()=>{unsubscribe?.();controller?.dispose();bridge?.dispose();dialog.remove();if(realToolsDialog===dialog)realToolsDialog=null;},{once:true});
    }catch(e){controller?.dispose();bridge?.dispose();dialog.remove();throw e;}
  }
  async function openBiggyReaWebsite(trigger, admitted = () => true) {
    const asset = '/static/biggy-rea-website.js?v=6f9e15678af4c97f';
    try { await loadBiggySharedAsset('script', asset); }
    catch (error) {
      document.querySelector(`script[data-biggy-shared-asset="${asset}"]`)?.remove();
      throw error;
    }
    if (!admitted()) return;
    closeBiggyVisionSurface({ restoreFocus: false });
    if (closeBiggyFleetDesktop() === false) return;
    openBiggyCentralSurface('rea');
    if (biggyPlannerWorkspaceKind === 'rea' && trigger?.isConnected) biggyPlannerWorkspacePanel.__reaTrigger = trigger;
  }
  async function openBiggyReaSoftware(trigger, admitted = () => true) {
    const asset = '/static/biggy-rea-software.js?v=c011f17e49a16898';
    try { await loadBiggySharedAsset('script', asset); }
    catch (error) {
      document.querySelector(`script[data-biggy-shared-asset="${asset}"]`)?.remove();
      throw error;
    }
    if (!admitted()) return;
    closeBiggyVisionSurface({ restoreFocus: false });
    if (closeBiggyFleetDesktop() === false) return;
    openBiggyCentralSurface('rea-software');
    if (biggyPlannerWorkspaceKind === 'rea-software' && trigger?.isConnected) biggyPlannerWorkspacePanel.__reaTrigger = trigger;
  }
  async function openBiggyReaWorkspace(trigger, admitted = () => true) {
    await loadBiggySharedAsset('link', '/static/biggy-rea-workspace.css?v=a70986b50230a70c');
    await loadBiggySharedAsset('script', '/static/biggy-rea-workspace.js?v=e812113e013da6d3');
    if (!admitted()) return;
    closeBiggyVisionSurface({ restoreFocus: false });
    if (closeBiggyFleetDesktop() === false) return;
    openBiggyCentralSurface('rea-workspace');
    if (biggyPlannerWorkspaceKind === 'rea-workspace' && trigger?.isConnected) biggyPlannerWorkspacePanel.__reaTrigger = trigger;
  }
  let photometricsOwnerScope = '', photometricsStorage = null, photometricsOpenGeneration = 0;
  async function openBiggyPhotometrics(mode, trigger, admitted = () => true) {
    const sid = currentOriginalToolsSessionId(), originalSurface = biggyPlannerWorkspaceKind;
    const initialProfile = typeof S === 'undefined' ? '' : S.activeProfile || S.session?.profile || '';
    const generation = ++photometricsOpenGeneration;
    await loadBiggyCalcAsset('link', '/static/biggy-photometrics.css?v=dcc15a851ad92f2f');
    await loadBiggyCalcAsset('script', '/static/biggy-photometrics-engine.js?v=d7edf17780c25284');
    await loadBiggyCalcAsset('script', '/static/biggy-photometrics.js?v=e5f18188f254b080');
    let owner = '';
    try {
      const auth = await api('/api/auth/status', {method:'GET', timeoutMs:4000, retries:0, timeoutToast:false, redirect401:false});
      if (sid && auth.logged_in && typeof auth.user === 'string' && auth.user && (!auth.bound_profile || auth.bound_profile === 'biggy')) owner = JSON.stringify([auth.user, auth.bound_profile || '']);
    } catch (_) { /* The local tool still works transiently without qualified owner storage. */ }
    const profile = typeof S === 'undefined' ? '' : S.activeProfile || S.session?.profile || '';
    if (!admitted() || generation !== photometricsOpenGeneration || currentOriginalToolsSessionId() !== sid || profile !== initialProfile || biggyPlannerWorkspaceKind !== originalSurface) return;
    photometricsOwnerScope = owner;
    try { photometricsStorage = owner ? localStorage : null; } catch (_) { photometricsStorage = null; }
    closeBiggyToolsSurfaces();
    closeBiggyVisionSurface({restoreFocus:false});
    if (closeBiggyFleetDesktop() === false) return;
    openBiggyCentralSurface(mode === 'studio' ? 'photometrics-studio' : 'photometrics-quick');
    if (biggyPlannerWorkspacePanel && trigger?.isConnected) biggyPlannerWorkspacePanel.__photometricsTrigger = trigger;
  }
  function openBiggyUglys(trigger, admitted = () => true) {
    if (!admitted()) return;
    closeBiggyToolsSurfaces();
    setBiggyPaRailOpen(false, { closeCards: true });
    closeBiggyVisionSurface({restoreFocus:false});
    if (closeBiggyFleetDesktop() === false) return;
    openBiggyCentralSurface('uglys-reference');
    if (biggyPlannerWorkspaceKind === 'uglys-reference' && trigger?.isConnected) biggyPlannerWorkspacePanel.__referenceTrigger = trigger;
  }
  async function openBiggyCalcCategory(panel, admitted = () => true) {
    const modes = ['power','dc','wire','conduit','motor','ground'];
    if (panel !== 'phaseworks' && !modes.includes(panel)) throw Error('module_panel_invalid');
    if (!admitted()) return;
    if (biggyPlannerWorkspaceKind !== 'biggycalc') await openBiggyCalc(undefined, admitted);
    if (!admitted() || biggyPlannerWorkspaceKind !== 'biggycalc') return;
    if (panel !== 'phaseworks') {
      const button = biggyPlannerWorkspacePanel?.querySelector('.biggycalc-tabs button[data-mode="'+panel+'"]');
      if (!button || button.disabled) throw Error('module_panel_unavailable');
      button.click(); // Existing owner category control; no engine dispatch or input write.
    }
  }
  // webui-look01: the marker and pressed state the owner's rail button sets (see selectPanel), for voice-driven panel changes.
  function syncBiggyHermesPanelClose() {
    // One Close for every Hermes ring panel (ring, strip or voice opened it).
    if (!window.__biggyHermesCloseHooked && typeof window.switchPanel === 'function') {
      const original = window.switchPanel;
      window.switchPanel = async function (...args) {
        try { return await original.apply(this, args); }
        finally { setTimeout(syncBiggyHermesPanelClose, 60); setTimeout(syncBiggyHermesPanelClose, 400); }
      };
      window.__biggyHermesCloseHooked = true;
    }
    let close = document.getElementById('biggyHermesPanelClose');
    const panel = typeof _currentPanel === 'string' ? _currentPanel : (document.querySelector('main.main')?.dataset.biggyHermesPanel || 'chat');
    const views = [...document.querySelectorAll('main.main .main-view, aside.sidebar')].map((node) => [node, node.getBoundingClientRect()])
      .filter(([node, r]) => r.width > 200 && r.height > 160 && r.top > 40 && getComputedStyle(node).display !== 'none' && getComputedStyle(node).visibility !== 'hidden')
      .sort((x, y) => (y[1].width * y[1].height) - (x[1].width * x[1].height));
    if (!panel || panel === 'chat' || !views.length) { if (close) close.hidden = true; return; }
    if (!close) {
      close = el('button', 'biggy-hermes-panel-close');
      close.type = 'button';
      close.id = 'biggyHermesPanelClose';
      close.textContent = 'Close';
      close.addEventListener('click', async (event) => {
        event.preventDefault();
        close.hidden = true;
        const open = typeof _currentPanel === 'string' ? _currentPanel : '';
        try { await navigateBiggyWebui(open, true); }
        catch (_) { if (typeof window.switchPanel === 'function') await window.switchPanel('chat'); }
        if (typeof _currentPanel !== 'string' || _currentPanel === 'chat') markBiggyHermesPanel('chat');
        else syncBiggyHermesPanelClose();
      });
      document.body.appendChild(close);
      window.addEventListener('resize', syncBiggyHermesPanelClose);
    }
    const r = views[0][1];
    close.style.top = `${Math.round(r.top + 10)}px`;
    close.style.right = `${Math.round(window.innerWidth - r.right + 12)}px`;
    close.setAttribute('aria-label', `Close ${panel}`);
    close.hidden = false;
  }
  function markBiggyHermesPanel(next) {
    const main = document.querySelector('main.main');
    if (main) {
      if (next === 'chat') delete main.dataset.biggyHermesPanel;
      else main.dataset.biggyHermesPanel = next;
    }
    document.querySelectorAll('#biggyHermesStrip .biggy-hermes-panel:not(.biggy-hermes-tools)').forEach((node) => {
      const active = next !== 'chat' && node.dataset.panel === next;
      node.classList.toggle('active', active);
      node.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    syncBiggyHermesPanelClose();
  }
  async function navigateBiggyWebui(panel, closing, admitted = () => true) {
    // 2026-11-27: every orb button (the Hermes rail) by voice: chat, kanban, spaces, todos, insights and logs too.
    if (!['profiles','tasks','skills','memory','chat','kanban','workspaces','todos','insights','logs'].includes(panel)) throw Error('webui_panel_invalid');
    if (typeof _currentPanel !== 'string' || typeof switchPanel !== 'function'
        || typeof _isDesktopWidth !== 'function' || typeof expandSidebar !== 'function'
        || typeof closeMobileSidebar !== 'function') throw Error('webui_owner_unavailable');
    if (!admitted() || closing && (panel === 'chat' || _currentPanel !== panel)) return;
    const target = closing ? 'chat' : panel;
    const changed = await switchPanel(target, {fromRailClick: !_isDesktopWidth()});
    if (changed === false || !admitted()) return;
    markBiggyHermesPanel(target);
    if (closing || target === 'chat') closeMobileSidebar();
    else if (_isDesktopWidth()) expandSidebar();
  }
  // Governed commands share these exact owner functions; no second pane implementation.
  const closeModuleSurface = kind => {
    if (biggyPlannerWorkspaceKind === kind) closeBiggyPlannerWorkspace();
  };
  // Settings navigation only: exact existing owner functions and menu proxies.
  const settingsSections = ['conversation','appearance','preferences','providers','plugins','extensions','system','help'];
  const settingsMenu = panel => document.getElementById(panel === 'model' ? 'composerModelDropdown' : 'composerReasoningDropdown');
  const settingsShown = () => typeof _currentPanel !== 'undefined' && _currentPanel === 'settings'
    && document.getElementById('mainSettings')?.offsetWidth > 0;
  const settingsClean = admitted => {
    if (!admitted() || typeof _settingsDirty !== 'boolean' || _settingsDirty) throw Error('settings_dirty_or_scope_changed');
  };
  // settings-look01: the same marker the owner's SETTINGS button sets, so a voice-opened Settings page gets the Biggy look
  // and the button's pressed state stays true to what is on screen.
  const markSettingsPanel = on => {
    const main = document.querySelector('main.main');
    if (main) {
      if (on) main.dataset.biggyHermesPanel = 'settings';
      else if (main.dataset.biggyHermesPanel === 'settings') delete main.dataset.biggyHermesPanel;
    }
    document.querySelectorAll('#biggyHermesStrip .biggy-hermes-panel:not(.biggy-hermes-tools)').forEach((node) => {
      const mine = node.dataset.panel === 'settings';
      if (!on && !mine) return;
      node.classList.toggle('active', on && mine);
      node.setAttribute('aria-pressed', on && mine ? 'true' : 'false');
    });
  };
  const openSettingsSection = async (panel, admitted) => {
    settingsClean(admitted);
    if (!settingsSections.includes(panel)) throw Error('settings_section_unknown');
    const entry = document.querySelector('[data-settings-section="' + panel + '"]');
    if (!entry || entry.hidden || getComputedStyle(entry).display === 'none') throw Error('settings_section_unavailable');
    if (typeof switchPanel !== 'function' || typeof switchSettingsSection !== 'function') throw Error('settings_owner_unavailable');
    if (!settingsShown()) await switchPanel('settings');
    settingsClean(admitted);
    if (!settingsShown()) throw Error('settings_open_unconfirmed');
    markSettingsPanel(true);
    switchSettingsSection(panel);
  };
  const openSettingsMenu = async (panel, admitted) => {
    settingsClean(admitted);
    const source = document.getElementById(panel === 'model' ? 'composerModelChip' : 'composerReasoningChip');
    const proxy = document.getElementById(panel === 'model' ? 'biggySettingsModelProxy' : 'biggySettingsEffortProxy');
    const menu = settingsMenu(panel);
    const effortWrap = document.getElementById('composerReasoningWrap');
    if (panel === 'effort' && (!effortWrap || effortWrap.hidden || effortWrap.style.display === 'none')) throw Error('settings_menu_unavailable');
    // Hidden effort means this model/provider has no available reasoning control.
    if (!source || source.hidden || source.style.display === 'none' || source.disabled || !proxy || proxy.disabled || !menu)
      throw Error('settings_menu_unavailable');
    // 2026-11-27: Settings opened only to reach this menu is closed again with it (it was left behind).
    if (!settingsShown()) { await openSettingsSection('conversation', admitted); settingsOpenedForMenu = true; }
    settingsClean(admitted);
    if (!menu.classList.contains('open')) proxy.click();
  };
  let settingsOpenedForMenu = false;
  const closeSettingsMenu = (close, admitted) => {
    settingsClean(admitted); close();
    if (settingsOpenedForMenu && settingsShown() && !settingsMenu('model')?.classList.contains('open')
        && !settingsMenu('effort')?.classList.contains('open')) { _closeSettingsPanel(); if (!settingsShown()) markSettingsPanel(false); }
    settingsOpenedForMenu = false;
  };
  window.BiggySettingsViews = Object.freeze({
    settings_open: openSettingsSection,
    settings_close: (_panel, admitted) => { settingsClean(admitted); if (settingsShown()) {
      if (settingsMenu('model')?.classList.contains('open') || settingsMenu('effort')?.classList.contains('open')) throw Error('settings_menu_still_open');
      _closeSettingsPanel();
      if (!settingsShown()) markSettingsPanel(false);
    } },
    model_selector_open: (_panel, admitted) => openSettingsMenu('model', admitted),
    model_selector_close: (_panel, admitted) => closeSettingsMenu(closeModelDropdown, admitted),
    model_effort_open: (_panel, admitted) => openSettingsMenu('effort', admitted),
    model_effort_close: (_panel, admitted) => closeSettingsMenu(closeReasoningDropdown, admitted),
    shown: (action, panel) => action.startsWith('settings_') ? settingsShown()
      && (action === 'settings_close' || document.getElementById('settingsPane' + panel[0].toUpperCase() + panel.slice(1))?.classList.contains('active'))
      : !!settingsMenu(panel)?.classList.contains('open'),
  });

  // Governed personal navigation reuses Workspace/Daily/Brief owner controls only.
  const personalWorkspace = () => {
    const frame=biggyPlannerWorkspaceFrame;
    try { return biggyPlannerWorkspaceKind==='workspace' && frame?.ownerDocument===document
      && frame.contentWindow.location.origin===location.origin && frame.contentWindow.location.pathname===BIGGY_WORKSPACE_URL
      && frame.contentDocument?.getElementById('app') && !frame.contentDocument.getElementById('app').hidden ? frame : null; }
    catch (_) { return null; }
  };
  const personalDailyClean = doc => {
    const dialog=doc.getElementById('workspace-daily-dialog');
    if (!dialog) throw Error('daily_unavailable');
    const goal=dialog.querySelector('.daily-paper-goal');
    if(typeof goal?.__dailyGoalHasUnsaved!=='function' || goal.__dailyGoalHasUnsaved()
       || dialog.querySelector('.daily-paper-goal details[open],.daily-office-entry:not([hidden]),.daily-appointment-entry:not([hidden])')
       || String(dialog.querySelector('.daily-paper-notes-box')?.value||'').trim()
       || dialog.querySelector('dialog[open],[data-dirty="true"],[aria-busy="true"]')) throw Error('daily_editor_preserved');
  };
  const personalLeaseMatches = frame => !!personalWorkspaceLease && personalWorkspaceLease.panel===biggyPlannerWorkspacePanel
    && personalWorkspaceLease.frame===frame && personalWorkspaceLease.sid===currentOriginalToolsSessionId()
    && personalWorkspaceLease.doc===frame?.contentDocument;
  const personalSafe = (admitted, doc) => {
    if(!admitted() || biggyPlannerHealth?.isOpen || biggyPlannerWhiteboardDock
       || [...document.querySelectorAll('dialog[open]')].some(n=>n.offsetWidth)) throw Error('personal_scope_or_editor_preserved');
    if(doc && personalWorkspace()?.contentDocument!==doc)throw Error('workspace_changed');
    if(doc && [...doc.querySelectorAll('dialog[open]')].some(n=>n.id!=='workspace-daily-dialog'))throw Error('workspace_dialog_preserved');
    if(doc){const state=inspectBiggyWorkspace();if(!state.known||state.dirty||state.pending)throw Error(state.reason||'workspace_state_unavailable');}
    if(doc?.getElementById('workspace-daily-dialog'))personalDailyClean(doc);
  };
  const personalReady = async (admitted,panel) => {
    personalSafe(admitted);
    if(biggyPlannerWorkspacePanel && biggyPlannerWorkspaceKind!=='workspace')throw Error('existing_central_editor_preserved');
    if(!biggyPlannerWorkspacePanel){
      openBiggyPlannerWorkspace({origin:'personal'});
      personalWorkspaceLease={panel:biggyPlannerWorkspacePanel,frame:biggyPlannerWorkspaceFrame,doc:null,sid:currentOriginalToolsSessionId(),consumers:new Set()};
      window.BiggyWorkspaceSafety.beginOpen(panel==='brief'?'daily_brief_open':panel==='reviews'?'planner_reviews_open':'daily_planner_open');
    }
    const until=Date.now()+8500;
    while(Date.now()<until){personalSafe(admitted);const frame=personalWorkspace();if(frame&&inspectBiggyWorkspace(frame).known){personalSafe(admitted,frame.contentDocument);if(personalWorkspaceLease?.frame===frame&&!personalWorkspaceLease.doc&&workspaceOpeningLease?.frame===frame&&workspaceOpeningLease.until>Date.now()&&personalWorkspaceLease.sid===currentOriginalToolsSessionId())personalWorkspaceLease.doc=frame.contentDocument;window.BiggyWorkspaceSafety.finishOpen();return frame;}await new Promise(r=>setTimeout(r,40));}
    throw Error('workspace_unavailable');
  };
  const personalOpen = async (panel,admitted) => {
    const frame=await personalReady(admitted,panel),doc=frame.contentDocument;
    const acquired=()=>{
      if(!personalLeaseMatches(frame))return;personalWorkspaceLease.consumers.add(panel);
      const dialog=doc.getElementById('workspace-daily-dialog');
      if(panel!=='brief'&&dialog&&!dialog.__biggyOwnedWorkspaceClose){
        dialog.__biggyOwnedWorkspaceClose=true;dialog.addEventListener('close',()=>{
          if(!personalLeaseMatches(frame)||frame.contentDocument!==doc)return;
          try{personalClose('daily',()=>personalLeaseMatches(frame));}
          catch(_){/* Native close preserves its exact Workspace when an editor or operation remains. */}
        });
      }
    };
    if(panel==='brief'){
      if(doc.getElementById('workspace-daily-dialog')?.open)throw Error('daily_dialog_preserved');
      if(!biggyPlannerBriefFrame){const button=doc.getElementById('open-daily-brief');if(!button||button.disabled)throw Error('brief_unavailable');openBiggyPlannerBrief(frame,button);}
      acquired();return;
    }
    if(biggyPlannerBriefFrame)throw Error('brief_preserved');
    const dialog=doc.getElementById('workspace-daily-dialog'),button=doc.getElementById('workspace-daily-open');
    if(!button||button.disabled||!dialog)throw Error('daily_unavailable');
    if(!dialog.open)button.click();
    personalSafe(admitted,doc);
    if(panel==='reviews'){
      const until=Date.now()+1500;
      while(Date.now()<until){
        personalSafe(admitted,doc);
        const jump=dialog.querySelector('button[aria-controls="daily-ongoing-work"]');
        if(jump&&!jump.disabled){jump.click();acquired();return;}
        await new Promise(r=>setTimeout(r,40));
      }
      throw Error('planner_reviews_unavailable');
    }
    acquired();
  };
  const personalClose = (panel,admitted) => {
    const frame=personalWorkspace();personalSafe(admitted,frame?.contentDocument);
    if(panel==='brief'){
      if(biggyPlannerBriefFrame){
        const doc=biggyPlannerBriefFrame.contentDocument;
        if(!doc || biggyPlannerBriefFrame.contentWindow.location.origin!==location.origin
           ||biggyPlannerBriefFrame.contentWindow.location.pathname!=='/api/biggy/pa/daily-brief/view'
           ||!doc.getElementById('daily-brief-preview') || doc.querySelector('[aria-busy="true"],dialog[open]'))throw Error('brief_busy_or_unavailable');
        closeBiggyPlannerBrief({restoreFocus:false});
      }
    }else if(frame){const dialog=frame.contentDocument.getElementById('workspace-daily-dialog');if(dialog?.open)dialog.close();}
    if(frame&&personalLeaseMatches(frame)){
      if(panel==='brief')personalWorkspaceLease.consumers.delete('brief');
      else {personalWorkspaceLease.consumers.delete('daily');personalWorkspaceLease.consumers.delete('reviews');}
      if(!personalWorkspaceLease.consumers.size){personalSafe(admitted,frame.contentDocument);closeBiggyPlannerWorkspace({restorePlanner:false,restoreFocus:false});}
    }
  };
  window.BiggyPersonalViews=Object.freeze({
    daily_brief_open: admitted=>personalOpen('brief',admitted),daily_brief_close: admitted=>personalClose('brief',admitted),
    daily_planner_open: admitted=>personalOpen('daily',admitted),daily_planner_close: admitted=>personalClose('daily',admitted),
    planner_reviews_open: admitted=>personalOpen('reviews',admitted),planner_reviews_close: admitted=>personalClose('reviews',admitted),
    shown: panel=>panel==='brief'?!!biggyPlannerBriefFrame&&biggyPlannerBriefFrame.offsetWidth>0
      :!!personalWorkspace()?.contentDocument?.getElementById('workspace-daily-dialog')?.open
        &&(panel!=='reviews'||!!personalWorkspace().contentDocument.getElementById('daily-ongoing-work')?.contains(personalWorkspace().contentDocument.activeElement)),
  });

  // Existing Email subscriptions module owns the list/filter dialog; navigation only.
  const mailListWorkspace = () => {
    const frame=biggyPlannerWorkspaceFrame;
    try { return biggyPlannerWorkspaceKind==='workspace' && frame?.ownerDocument===document
      && frame.contentWindow.location.origin===location.origin && frame.contentWindow.location.pathname===BIGGY_WORKSPACE_URL
      && frame.contentDocument?.getElementById('app') && !frame.contentDocument.getElementById('app').hidden ? frame : null; }
    catch (_) { return null; }
  };
  const mailListSafe = (admitted,doc) => {
    if(!admitted() || biggyPlannerHealth?.isOpen || biggyPlannerWhiteboardDock || biggyPlannerBriefFrame
       || [...document.querySelectorAll('dialog[open]')].some(n=>n.offsetWidth))throw Error('mail_list_scope_or_editor_preserved');
    if(doc && mailListWorkspace()?.contentDocument!==doc)throw Error('workspace_changed');
    if(doc && [...doc.querySelectorAll('dialog[open]')].some(n=>n.id!=='biggyEmailSubscriptions'))throw Error('workspace_dialog_preserved');
    const dialog=doc?.getElementById('biggyEmailSubscriptions');
    if(dialog?.querySelector('form') || [...(dialog?.querySelectorAll('button')||[])].some(n=>n.textContent==='Refresh'&&n.disabled))throw Error('subscription_editor_or_read_preserved');
  };
  const mailListReady = async admitted => {
    mailListSafe(admitted);
    if(biggyPlannerWorkspacePanel && biggyPlannerWorkspaceKind!=='workspace')throw Error('existing_central_editor_preserved');
    if(!biggyPlannerWorkspacePanel)openBiggyPlannerWorkspace();
    const until=Date.now()+6000;
    while(Date.now()<until){mailListSafe(admitted);const frame=mailListWorkspace();if(frame){mailListSafe(admitted,frame.contentDocument);return frame;}await new Promise(r=>setTimeout(r,40));}
    throw Error('workspace_unavailable');
  };
  const mailListShown = panel => {
    const dialog=mailListWorkspace()?.contentDocument.getElementById('biggyEmailSubscriptions');
    return !!dialog?.open && dialog.offsetWidth>0 && dialog.querySelector('h2')?.textContent===(panel==='rules'?'Email filters':'Subscriptions');
  };
  const mailListOpen = async (panel,admitted) => {
    const frame=await mailListReady(admitted),doc=frame.contentDocument;
    if(mailListShown(panel))return; // No implicit refresh on an already-open exact view.
    const module=await import('/static/biggy-email-subscriptions.js?v=email-subscriptions-v2');
    mailListSafe(admitted,doc);
    module.openEmailSubscriptions(doc,panel);
  };
  const mailListClose = (panel,admitted) => {
    const doc=mailListWorkspace()?.contentDocument;mailListSafe(admitted,doc);
    const dialog=doc?.getElementById('biggyEmailSubscriptions');
    if(mailListShown(panel))dialog.close(); // Existing owner Close; another view is preserved.
  };
  window.BiggyMailListViews=Object.freeze({
    email_filters_open: admitted=>mailListOpen('rules',admitted),email_filters_close: admitted=>mailListClose('rules',admitted),
    subscriptions_open: admitted=>mailListOpen('subscriptions',admitted),subscriptions_close: admitted=>mailListClose('subscriptions',admitted),
    shown:mailListShown,
  });

  window.BiggyModuleViews = Object.freeze({
    webui_open: (panel, admitted) => navigateBiggyWebui(panel, false, admitted),
    webui_close: (panel, admitted) => navigateBiggyWebui(panel, true, admitted),
    armory_open: (_panel, admitted) => openBiggyToolArmoryCatalog(undefined, 'catalog', admitted),
    armory_close: () => closeModuleSurface('armory'),

    phaseworks_open: (panel, admitted) => openBiggyCalcCategory(panel, admitted),
    uglys_open: (_panel, admitted) => openBiggyUglys(undefined, admitted),
    uglys_close: () => closeModuleSurface('uglys-reference'),
    phaseworks_close: () => closeModuleSurface('biggycalc'),
    luminous_open: (_panel, admitted) => openBiggyPhotometrics('quick', undefined, admitted),
    luminous_close: () => closeModuleSurface('photometrics-quick'),
    visual_ies_open: (_panel, admitted) => openBiggyPhotometrics('studio', undefined, admitted),
    visual_ies_close: () => closeModuleSurface('photometrics-studio'),
    vision_open: (panel, admitted) => openBiggyVisionSurface(panel, admitted),
    vision_close: panel => {
      if (panel === 'camera') window.BiggyTdCameraOverlay?.closeSettings?.();
      else if (panel === 'presentation') window.BiggyPresentation?.closeSettings?.();
      else if (panel === 'surface' || biggyVisionSurfaceActive === panel) closeBiggyVisionSurface();
    },
    rea_open: (panel, admitted) => ({website: openBiggyReaWebsite, software: openBiggyReaSoftware,
                         workspace: openBiggyReaWorkspace})[panel]?.(undefined, admitted),
    rea_close: panel => closeModuleSurface({website: 'rea', software: 'rea-software',
                                           workspace: 'rea-workspace'}[panel]),
  });

  // TOOLS > LAB (2026-12-01): coin scope (on TD, SharpCap), Jetson Orin Nano (192.168.0.39), Raspberry Pi 5 (pi5, 2026-12-02) and Ender printer (Pi 4, not onboarded yet).
  // Status only for now; controls come with each routine rebuild.
  function appendBiggyLabTools(body) {
    if (!body) return;
    const built = body.querySelector('.biggy-lab-tools');
    if (built) { built.__labRefresh?.(null); return; }   // 2026-12-16 (Rick): lamps re-read every time Tools is shown
    const group = el('section', 'biggy-tools-group biggy-lab-tools');
    const heading = document.createElement('h3'); heading.textContent = 'LAB';
    const status = el('p', 'biggy-lab-status'); status.setAttribute('role', 'status'); status.hidden = true;
    const make = (label) => {
      const button = el('button', 'biggy-fleet-machine biggy-tool-launch'); button.type = 'button';
      button.innerHTML = `<span class="biggy-fleet-state" aria-hidden="true"></span><span>${label}</span>`;
      return button;
    };
    // 2026-12-14 (Rick 10:06): JETSON dropped from LAB; the printer is VULCAN (OctoPrint on the K8 Plus, 192.168.0.127).
    const pi5 = make('PI5'), tesla = make('TESLA'), printer = make('VULCAN'), robot = make('TALOS-01');   // TESLA (Beelink SER): back bench (Rick 2026-12-16)
    // TOOLS > INSTRUMENTS (owner 2026-12-06): microscope moved here from LAB;
    // OSCILLOSCOPE (Siglent SDS814X HD) opens static/biggy-scope.js; SIGNAL GENERATOR (UNI-T UTG962E) opens static/biggy-siggen.js;
    // POWER SUPPLY (EvenTek KPS305D via the Pi 5 Bench Controller) opens static/biggy-bench.js.
    const instruments = el('section', 'biggy-tools-group biggy-lab-tools biggy-instrument-tools');
    const instrumentsHeading = document.createElement('h3'); instrumentsHeading.textContent = 'INSTRUMENTS';
    const instrumentStatus = el('p', 'biggy-lab-status'); instrumentStatus.setAttribute('role', 'status'); instrumentStatus.hidden = true;
    const scope = make('MICROSCOPE'), oscilloscope = make('OSCILLOSCOPE'), siggen = make('SIGNAL GENERATOR'), psu = make('POWER SUPPLY');
    const LAMP = { ready: 'is-online', online: 'is-online', app_off: 'is-busy', not_seen: 'is-offline', offline: 'is-offline', td_unreachable: 'is-error' };
    const paint = (button, state) => {
      button.classList.remove('is-online', 'is-busy', 'is-offline', 'is-error');
      if (LAMP[state?.state]) button.classList.add(LAMP[state.state]);
      button.title = state?.detail || '';
    };
    async function refresh(show, out = status) {
      try {
        const response = await fetch('/api/biggy/lab/status', { credentials: 'same-origin', cache: 'no-store' });
        if (!response.ok) throw new Error(`Lab status unavailable (${response.status})`);
        const data = await response.json();
        paint(scope, data.scope); paint(pi5, data.pi5); paint(tesla, data.tesla); paint(printer, data.printer);
        paint(oscilloscope, data.oscilloscope); paint(siggen, data.signal_generator); paint(psu, data.power_supply);   // powered state (Rick 2026-12-15)
        if (show) { const s = data[show]; out.textContent = `${show === 'scope' ? 'MICROSCOPE' : show === 'printer' ? 'VULCAN' : show.toUpperCase()} · ${s.label}`; out.title = s.detail || ''; out.hidden = false; }
      } catch (error) {
        if (show) { out.textContent = String(error.message || 'Lab status unavailable'); out.hidden = false; }
      }
    }
    // MICROSCOPE (Rick 2026-12-16): start SharpCap on Tesla and open Tesla's desktop on it (shared with Biggy).
    scope.addEventListener('click', async () => {
      instrumentStatus.hidden = true;
      const r = await openBiggyMicroscope();
      if (!r.ok) { instrumentStatus.textContent = `MICROSCOPE · ${r.detail}`; instrumentStatus.hidden = false; }
      setTimeout(() => refresh(), 8000);
    });
    // Instrument panes: oscilloscope (SDS814X HD face), signal generator (UTG962E face) and the Bench Controller (KPS305D read
    // through the Pi 5). Simulated until each instrument is connected. One opener, shared with Biggy (window.BiggyInstruments).
    for (const [button, key, name] of [[oscilloscope, 'oscilloscope', 'Oscilloscope'], [siggen, 'signal_generator', 'Signal generator'], [psu, 'power_supply', 'Bench controller']]) {
      button.addEventListener('click', () => {
        instrumentStatus.hidden = true;
        openBiggyInstrument(key).catch((error) => { instrumentStatus.textContent = String(error.message || `${name} pane could not open.`); instrumentStatus.hidden = false; });
      });
    }
    pi5.addEventListener('click', () => openLabDevPane('machine-pi5', 'PI5'));
    tesla.addEventListener('click', () => openLabDevPane('machine-tesla', 'TESLA'));
    printer.addEventListener('click', async () => {
      printer.disabled = true;
      status.hidden = true;
      try {
        await openBiggyVulcan(printer);
      } catch (error) {
        status.textContent = error.message || 'VULCAN unavailable';
        status.hidden = false;
        refresh('printer');
      } finally { printer.disabled = false; }
    });
    // ROSpider operator pane (HEPHAESTUS robot; owner 2026-12-06: under LAB after PRINTER)
    robot.addEventListener('click', async () => {
      status.hidden = true;
      try {
        await openBiggyRospider();
      } catch (error) {
        status.textContent = String(error.message || 'TALOS-01 pane could not open.'); status.hidden = false;
      }
    });
    (async () => {
      try {
        const r = await fetch('/api/hephaestus/status', { credentials: 'same-origin', cache: 'no-store' });
        const st = await r.json();
        robot.classList.add(st.bridge ? 'is-online' : 'is-offline');
        robot.title = st.bridge ? `TALOS-01 bridge via ${st.via} (${st.addr})` : 'TALOS-01 bridge not reachable';
      } catch (_) { robot.classList.add('is-offline'); }
    })();
    group.append(heading, pi5, tesla, printer, robot, status); body.append(group);
    const breadboard = make('ARDUINO BREADBOARD STATION');
    breadboard.classList.add('is-online'); breadboard.title = 'Arduino Breadboard Station';   // always on (Rick 2026-12-15 04:17)
    breadboard.addEventListener('click', async () => {
      breadboard.disabled = true;
      instrumentStatus.hidden = true;
      try {
        await loadBiggyCalcAsset('link', '/static/biggy-breadboard.css?v=5');
        const station = await import('/static/biggy-breadboard.js?v=8');
        if (!breadboard.isConnected) return;
        if (closeBiggyFleetDesktop() === false) return;
        station.openBreadboard(breadboard);
      } catch (error) {
        instrumentStatus.textContent = String(error.message || 'Breadboard station could not open.');
        instrumentStatus.hidden = false;
      } finally {
        breadboard.disabled = false;
      }
    });
    instruments.append(instrumentsHeading, scope, oscilloscope, siggen, psu, breadboard, instrumentStatus); body.append(instruments);
    refresh(null);
    // 2026-12-16 (Rick: PI5 lamp stayed off after the Pi came up): powered-state lamps follow the machines while Tools is open.
    group.__labRefresh = refresh;
    const labTimer = setInterval(() => {
      if (!group.isConnected) { clearInterval(labTimer); return; }
      if (group.offsetParent && !document.hidden) refresh(null);
    }, 15000);
  }

  function appendBiggyPhotometricsTools(body) {
    if (!body || body.querySelector('.biggy-photometrics-tools')) return;
    const group = el('section', 'biggy-tools-group biggy-photometrics-tools');
    group.setAttribute('aria-label', 'Photometric tools');
    const status = el('p'); status.setAttribute('role', 'status'); status.hidden = true;
    for (const [label, mode] of [['Luminous','quick'], ['Visual IES','studio']]) {
      const button = el('button', 'biggy-fleet-machine biggy-tool-launch'); button.type = 'button'; button.textContent = label;
      button.addEventListener('click', () => { status.hidden = true; openBiggyPhotometrics(mode, button).catch(error => { status.hidden = false; status.textContent = String(error.message || 'Photometrics could not open.'); }); });
      group.append(button);
    }
    group.append(status); body.append(group);
  }
  let biggyCalcOwnerScope = '', biggyCalcStorage = null, biggyCalcOpenGeneration = 0;
  async function loadBiggyCalcAsset(kind, url) {
    try { await loadBiggySharedAsset(kind, url); }
    catch (error) {
      document.querySelector(`${kind}[data-biggy-shared-asset="${url}"]`)?.remove();
      throw error;
    }
  }
  async function openBiggyCalc(trigger, admitted = () => true) {
    const sid = currentOriginalToolsSessionId(), originalSurface = biggyPlannerWorkspaceKind;
    // Idle-shell calculations are transient; persistence still requires a qualified owner conversation.
    const generation = ++biggyCalcOpenGeneration;
    await loadBiggyCalcAsset('link', '/static/biggycalc.css?v=3fcbf0db58bc0ff1');
    await loadBiggyCalcAsset('script', '/static/biggycalc-engine.js?v=21468030818df389');
    await loadBiggyCalcAsset('script', '/static/biggycalc-reference-data.js?v=3c53f065e2e2a201');
    await loadBiggyCalcAsset('script', '/static/biggycalc-edition-data.js?v=ea37ce49bb3923fd');
    await loadBiggyCalcAsset('script', '/static/biggycalc-electrical.js?v=1ad60255d240c5f3');
    await loadBiggyCalcAsset('script', '/static/biggycalc.js?v=4644f9d5032344b9');
    let owner = '';
    try {
      const auth = await api('/api/auth/status', {method:'GET', timeoutMs:4000, retries:0, timeoutToast:false, redirect401:false});
      if (sid && auth.logged_in && typeof auth.user === 'string' && auth.user) owner = JSON.stringify([auth.user, auth.bound_profile || '']);
    } catch (_) { /* Calculation still works without persistent owner storage. */ }
    if (!admitted() || generation !== biggyCalcOpenGeneration || currentOriginalToolsSessionId() !== sid || biggyPlannerWorkspaceKind !== originalSurface) return;
    biggyCalcOwnerScope = owner;
    try { biggyCalcStorage = owner ? localStorage : null; } catch (_) { biggyCalcStorage = null; }
    closeBiggyVisionSurface({restoreFocus:false});
    if (closeBiggyFleetDesktop() === false) return;
    openBiggyCentralSurface('biggycalc');
    if (biggyPlannerWorkspaceKind === 'biggycalc' && trigger?.isConnected) biggyPlannerWorkspacePanel.__calcTrigger = trigger;
  }
  function appendBiggyReaTools(body) {
    if(!body||body.querySelector('.biggy-rea-tools'))return;
    const group=el('section','biggy-tools-group biggy-rea-tools'),heading=document.createElement('h3'),status=document.createElement('p'),button=el('button','biggy-fleet-machine biggy-tool-launch');
    heading.textContent='REA';status.setAttribute('role','status');
    button.type='button';button.textContent='OPEN REA';button.onclick=()=>openBiggyReaWorkspace(button).catch(e=>{status.textContent=String(e.message);});
    const software=el('button','biggy-fleet-machine biggy-tool-launch');
    software.type='button';software.textContent='ANALYZE SOFTWARE';software.onclick=()=>openBiggyReaSoftware(software).catch(e=>{status.textContent=String(e.message);});
    const website=el('button','biggy-fleet-machine biggy-tool-launch');
    website.type='button';website.textContent='ANALYZE WEBSITE';website.onclick=()=>openBiggyReaWebsite(website).catch(e=>{status.textContent=String(e.message);});
    group.append(heading,status,button,website);body.append(group);
  }


  // Observe actual parent scope on existing UI events/mutations; no timer,
  // network polling, session assignment, draft mutation or source permission.
  window.biggyToolArmorySubscribeSessionChange = function(listener) {
    if (typeof listener !== 'function') throw new Error('Invalid Armory scope listener.');
    const scope = () => {
      try { return JSON.stringify([typeof S==='undefined'?'':S.session?.session_id||'',
        typeof S==='undefined'?'':S.session?.profile||'',typeof S==='undefined'?'':S.activeProfile||'',
        typeof _loadingSessionId==='undefined'?null:_loadingSessionId]); }
      catch (_) { return 'unavailable'; }
    };
    let previous=scope(),disposed=false;
    const check=()=>{ if(disposed)return;const current=scope();if(current!==previous){previous=current;listener();} };
    const afterEvent=()=>queueMicrotask(check);
    const observer=new MutationObserver(check);
    observer.observe(document.documentElement,{childList:true,subtree:true,characterData:true,attributes:true,
      attributeFilter:['class','data-session-id','data-profile','aria-busy']});
    document.addEventListener('click',afterEvent,true);
    window.addEventListener('popstate',afterEvent);
    window.addEventListener('focus',afterEvent);
    return ()=>{if(disposed)return;disposed=true;observer.disconnect();
      document.removeEventListener('click',afterEvent,true);window.removeEventListener('popstate',afterEvent);window.removeEventListener('focus',afterEvent);};
  };

  function canBrowseBiggyToolArmory() {
    return typeof window.api === 'function';
  }
  async function openBiggyToolArmoryCatalog(trigger, mode = 'catalog', admitted = () => true) {
    if (!admitted()) return;
    const asset = '/static/biggy-armory.js?v=20261110-astra-tools-14';
    try { await loadBiggySharedAsset('script', asset); }
    catch (error) {
      document.querySelector(`script[data-biggy-shared-asset="${asset}"]`)?.remove();
      throw error;
    }
    if (!admitted()) return; // Recheck retained scope/safety after the asset await.
    closeBiggyVisionSurface({ restoreFocus: false });
    if (closeBiggyFleetDesktop() === false) return;
    if (biggyPlannerWorkspaceKind !== 'armory' || mode === 'catalog') openBiggyCentralSurface('armory');
    biggyPlannerWorkspacePanel?.__biggyArmory?.selectMode(mode);
    if (biggyPlannerWorkspaceKind === 'armory' && trigger?.isConnected) {
      biggyPlannerWorkspacePanel.__armoryTrigger = trigger;
    }
  }

  function appendBiggyToolArmory(body) {
    if (!body || body.querySelector('.biggy-tool-armory')) return;
    const group = el('section', 'biggy-tools-group biggy-tool-armory');
    group.setAttribute('aria-labelledby', 'biggyToolArmoryHeading');
    group.innerHTML = '<h3 id="biggyToolArmoryHeading">TOOL ARMORY</h3>';
    const status = el('p', 'biggy-tool-armory-status');
    status.id = 'biggyToolArmoryStatus';
    status.textContent = canBrowseBiggyToolArmory()
      ? ''
      : 'Unavailable — Biggy API is not ready.';
    status.hidden = !status.textContent;
    group.appendChild(status);
    for (const label of ['OPEN TOOL ARMORY', 'MANAGE CONNECTIONS', 'FIND NEW TOOLS', 'ADD CUSTOM TOOL', 'BIGGY TOOLS']) {
      const button = el('button', 'biggy-fleet-machine biggy-tool-launch');
      button.type = 'button';
      button.textContent = label;
      button.disabled = !canBrowseBiggyToolArmory();
      button.addEventListener('click', async () => {
        button.disabled = true;
        try { await openBiggyToolArmoryCatalog(button, ({'OPEN TOOL ARMORY':'catalog','MANAGE CONNECTIONS':'connections','FIND NEW TOOLS':'find','ADD CUSTOM TOOL':'custom','BIGGY TOOLS':'biggy'})[label]); }
        catch (error) { status.hidden = false;status.textContent = String(error?.message || 'Tool Armory could not open.'); }
        finally { button.disabled = !canBrowseBiggyToolArmory(); }
      });
      button.setAttribute('aria-describedby', status.id);
      button.title = status.textContent;
      group.appendChild(button);
    }
    body.appendChild(group);
  }


  async function populateBiggyToolsRail(rail) {
    const body = rail.querySelector('.biggy-tools-rail-body');
    let runtime = null, runtimeError = null;
    try { runtime = await ensureSharedSmedleyTools(); } catch (error) { runtimeError = error; }
    if (!rail.isConnected) return;
    body.replaceChildren();
    // ENGINEERING TOOLS (owner 2026-12-06): POWER, MOTORS and LIGHTING open their tools beneath them, one at a time; then PHASEWORKS and UGLY'S.
    const eng = el('section', 'biggy-tools-group biggy-eng-tools'), subs = {};
    for (const [key, label] of [['standard', 'POWER'], ['motor', 'MOTORS'], ['lighting', 'LIGHTING']]) {
      const toggle = el('button', 'biggy-fleet-machine biggy-tool-launch biggy-eng-toggle'), list = el('div', 'biggy-eng-sub');
      toggle.type = 'button'; toggle.textContent = label; toggle.setAttribute('aria-expanded', 'false');
      list.id = `biggyEngSub-${key}`; list.hidden = true; toggle.setAttribute('aria-controls', list.id);
      toggle.addEventListener('click', () => {
        const open = list.hidden;
        for (const sub of Object.values(subs)) { sub.list.hidden = true; sub.toggle.setAttribute('aria-expanded', 'false'); }
        list.hidden = !open; toggle.setAttribute('aria-expanded', String(open));
      });
      subs[key] = { toggle, list }; eng.append(toggle, list);
    }
    for (const key of ['standard', 'motor']) {
      if (!runtime) { subs[key].list.textContent = `Tools unavailable: ${runtimeError?.message || 'not loaded'}`; continue; }
      runtime.tools.filter((tool) => tool.group === key).forEach((tool) => {
        const button = el('button', 'biggy-fleet-machine biggy-tool-launch is-online');
        button.type = 'button';
        button.textContent = tool.label;
        button.addEventListener('click', () => runtime.open(tool.id));
        subs[key].list.appendChild(button);
      });
    }
    appendBiggyPhotometricsTools(subs.lighting.list);
    appendBiggyEngReferenceButtons(eng);
    body.appendChild(eng);
    appendBiggyLabTools(body);
    appendBiggyProjectsLauncher(body);
    appendBiggyReaTools(body);
    appendBiggyToolArmory(body);
  }

  function installConversationSearchEntry(controls) {
    if (!controls || controls.querySelector('#biggyConversationSearchEntry')) return;
    const entry = el('button', 'biggy-settings-session-control');
    entry.id = 'biggyConversationSearchEntry'; entry.type = 'button';
    entry.textContent = 'Search conversations'; entry.setAttribute('aria-controls', 'panelChat');
    entry.setAttribute('aria-expanded', 'false');
    const notice = el('span', 'biggy-conversation-search-notice'); notice.setAttribute('role', 'status');
    controls.append(entry, notice);
    let opened = false, priorFocus = null, originalRole = null, originalLabel = null;
    const chat = document.getElementById('panelChat'), search = document.getElementById('sessionSearch');
    const settings = document.getElementById('mainSettings');
    const main = document.querySelector('main.main');
    const settingsOpen = () => !!settings && !!main?.classList.contains('showing-settings');
    const list = document.getElementById('sessionList');
    const empty = el('p', 'biggy-conversation-search-empty'); empty.setAttribute('role', 'status');
    function syncEmpty() {
      if (!opened || !list) return;
      const query = search.value.trim();
      // Native renderer retains batch/project/source controls even with zero result rows.
      const hasNativeState = !!list.querySelector('.session-list-error, .session-empty-note, .skeleton-list, .skeleton-row');
      const blank = query
        ? !list.querySelector('.session-item') && !hasNativeState
        : list.childElementCount === 0 && !list.textContent.trim();
      empty.hidden = !blank;
      const text = search.value.trim() ? 'No matching conversations.' : 'No conversations to display.';
      if (empty.textContent !== text) empty.textContent = text;
    }
    const toolbar = el('div', 'biggy-conversation-search-toolbar');
    const heading = el('strong'); heading.textContent = 'Search conversations';
    const close = el('button', 'biggy-conversation-search-close'); close.type = 'button';
    close.textContent = 'Close'; close.setAttribute('aria-label', 'Close conversation search');
    toolbar.append(heading, close);
    function restoreAttribute(node, name, value) { if (value === null) node.removeAttribute(name); else node.setAttribute(name, value); }
    function dismiss(restoreFocus = true) {
      if (!opened) return;
      opened = false; document.body.classList.remove('biggy-conversation-search-open');
      entry.setAttribute('aria-expanded', 'false');
      restoreAttribute(chat, 'role', originalRole); restoreAttribute(chat, 'aria-label', originalLabel);
      toolbar.remove(); empty.remove();
      if (restoreFocus && priorFocus?.isConnected && settingsOpen()) priorFocus.focus();
    }
    entry.addEventListener('click', () => {
      if (opened) { search.focus(); return; }
      if (!chat || !search || !list || list.parentElement !== chat || !settingsOpen()) {
        notice.textContent = 'Conversation search is unavailable in this view. Your conversation and draft are unchanged.'; return;
      }
      notice.textContent = ''; priorFocus = document.activeElement;
      originalRole = chat.getAttribute('role'); originalLabel = chat.getAttribute('aria-label');
      chat.setAttribute('role', 'dialog'); chat.setAttribute('aria-label', 'Search current-profile conversations');
      chat.prepend(toolbar); chat.insertBefore(empty, list); opened = true; syncEmpty();
      document.body.classList.add('biggy-conversation-search-open'); entry.setAttribute('aria-expanded', 'true'); search.focus();
    });
    close.addEventListener('click', () => dismiss());
    // Own Escape at capture phase while this pane is open; native global Settings handlers must not consume it.
    document.addEventListener('keydown', event => {
      if (!opened || event.isComposing) return;
      if (event.key === 'Escape' || event.key === 'Esc' || event.code === 'Escape') {
        event.preventDefault(); event.stopImmediatePropagation(); dismiss();
      }
    }, true);
    if (list) new MutationObserver(syncEmpty).observe(list, {childList: true, subtree: true});
    window.addEventListener('biggy:session-opened',()=>dismiss(false));
    // Native navigation and session selection retain ownership; presentation closes when Settings closes.
    if (main) new MutationObserver(() => { if (opened && !settingsOpen()) dismiss(false); })
      .observe(main, {attributes: true, attributeFilter: ['class']});
  }

  function installSettingsSessionControls() {
    const settings = document.getElementById('mainSettings');
    if (!settings) return null;
    let panel = settings.querySelector('#biggySettingsSessionControls');
    if (!panel) {
      panel = el('section', 'biggy-settings-session-controls');
      panel.id = 'biggySettingsSessionControls';
      panel.setAttribute('aria-label', 'Biggy session controls');
      panel.innerHTML = '<h3>SESSION CONTROLS</h3><p>Model and provider values are selected or service-reported. Model loading and actual use are unverified. Reasoning effort is requested; execution is unverified.</p>';
      const evidence = el('p'); evidence.id = 'biggyModelEvidence'; evidence.setAttribute('aria-label', 'Model and provider evidence');
      panel.appendChild(evidence);
      const controls = el('div', 'biggy-settings-session-control-row');
      panel.appendChild(controls);
      settings.insertBefore(panel, settings.firstChild);
    }
    if (!panel.querySelector('#biggySettingsClose')) {
      const header = el('div', 'biggy-settings-session-header');
      const heading = panel.querySelector('h3');
      panel.insertBefore(header, panel.firstChild);
      if (heading) header.appendChild(heading);
      const close = el('button', 'biggy-settings-session-control');
      close.id = 'biggySettingsClose';
      close.type = 'button';
      close.textContent = 'Close';
      close.setAttribute('aria-label', 'Close Settings');
      close.addEventListener('click', () => {
        // Native dismissal retains the unsaved-changes guard and destination.
        _closeSettingsPanel();
        if (!settingsShown()) {
          markSettingsPanel(false);
          document.getElementById('msg')?.focus({preventScroll: true});
        }
      });
      header.appendChild(close);
    }
    updateModelEvidenceNote();
    const controls = panel.querySelector('.biggy-settings-session-control-row');
    installConversationSearchEntry(controls);
    const placeNativeMenuInSettings = (menuId) => {
      const place = () => {
        const menu = document.getElementById(menuId);
        const panelRect = panel.getBoundingClientRect();
        if (!menu || !panelRect.width) return;
        let portal = document.getElementById('biggySettingsMenuPortal');
        if (!portal) {
          portal = el('div', 'biggy-settings-menu-portal');
          portal.id = 'biggySettingsMenuPortal';
          document.body.appendChild(portal);
        }
        if (!menu._biggySettingsMenuHome) {
          menu._biggySettingsMenuHome = { parent: menu.parentElement, nextSibling: menu.nextSibling };
          const restore = () => {
            if (menu.classList.contains('open')) return;
            const home = menu._biggySettingsMenuHome;
            if (home?.parent?.isConnected) home.parent.insertBefore(menu, home.nextSibling || null);
            delete menu._biggySettingsMenuHome;
            delete menu.dataset.biggySettingsMenuStaged;
            menu.classList.remove('biggy-settings-staged-menu');
            menu.style.removeProperty('position');
            menu.style.removeProperty('z-index');
            menu.style.removeProperty('--biggy-settings-menu-top');
            menu.style.removeProperty('--biggy-settings-menu-left');
            if (!portal.childElementCount) portal.remove();
            observer.disconnect();
          };
          const observer = new MutationObserver(() => {
            if (menu.dataset.biggySettingsMenuStaged === 'open') window.setTimeout(restore, 0);
          });
          observer.observe(menu, { attributes: true, attributeFilter: ['class'] });
        }
        if (menu.parentElement !== portal) portal.appendChild(menu);
        menu.classList.add('biggy-settings-staged-menu');
        // The regular cockpit selector targets each menu ID and is therefore
        // more specific than a class rule.  Pin this staged copy inline so it
        // cannot fall below the Settings overlay through that earlier rule.
        menu.style.setProperty('position', 'fixed', 'important');
        menu.style.setProperty('z-index', '141', 'important');
        if (menu.classList.contains('open')) menu.dataset.biggySettingsMenuStaged = 'open';
        menu.style.setProperty('--biggy-settings-menu-top', `${Math.round(panelRect.bottom + 8)}px`);
        menu.style.setProperty('--biggy-settings-menu-left', `${Math.round(panelRect.left)}px`);
      };
      place();
      window.requestAnimationFrame(place);
      window.setTimeout(place, 80);
      window.setTimeout(place, 240);
    };
    const makeProxy = (sourceId, proxyId, label, menuId, action) => {
      const source = document.getElementById(sourceId);
      if (!source || controls.querySelector(`#${proxyId}`)) return;
      const proxy = source.cloneNode(true);
      proxy.id = proxyId;
      proxy.removeAttribute('style');
      proxy.removeAttribute('onclick');
      proxy.className = 'biggy-settings-session-control';
      proxy.setAttribute('aria-label', label);
      proxy.title = label;
      proxy.addEventListener('click', (event) => {
        event.preventDefault();
        // The native handlers open synchronously.  Do not allow this mirror's
        // own bubbling click to reach Hermes' document-level outside-click
        // closer immediately afterward.
        event.stopPropagation();
        settings.dataset.biggySettingsMenu = menuId || '';
        // These call the Hermes handlers directly.  The composer copies are
        // intentionally hidden in cockpit mode, so clicking a hidden source
        // can leave its menu at stale prompt coordinates or do nothing.
        if (typeof action === 'function') action();
        if (menuId) placeNativeMenuInSettings(menuId);
      });
      controls.appendChild(proxy);
      const sync = () => { proxy.disabled = false; proxy.innerHTML = source.innerHTML; };
      sync();
      new MutationObserver(sync).observe(source, { attributes: true, childList: true, subtree: true });
    };
    makeProxy('composerWorkspaceChip', 'biggySettingsWorkspaceProxy', 'Change workspace', 'composerWsDropdown', () => {
      const nativeControl = document.getElementById('composerWorkspaceChip');
      if (!nativeControl) return;
      // Hermes disables the compact composer chip when no conversation is
      // focused.  Its workspace menu itself is valid session configuration,
      // so expose it through Settings and restore the original disabled state
      // immediately after the native handler has passed its guard.
      const wasDisabled = nativeControl.disabled;
      nativeControl.disabled = false;
      if (typeof window.toggleComposerWsDropdown === 'function') window.toggleComposerWsDropdown();
      else nativeControl.click();
      nativeControl.disabled = wasDisabled;
    });
    // Use the composer model picker: it is the live session control and its
    // menu can be re-anchored into this Settings surface.
    makeProxy('composerModelChip', 'biggySettingsModelProxy', 'Change selected model (load and use unverified)', 'composerModelDropdown', () => {
      document.getElementById('composerModelChip')?.click();
    });
    makeProxy('composerReasoningChip', 'biggySettingsEffortProxy', 'Change requested reasoning effort (execution unverified)', 'composerReasoningDropdown', () => {
      if (typeof window.toggleReasoningDropdown === 'function') window.toggleReasoningDropdown();
      else document.getElementById('composerReasoningChip')?.click();
    });
    if (!controls.querySelector('#biggySettingsRoundTripToggle')) {
      const ROUND_TRIP_KEY = 'biggy:round-trip-overlay:v1';
      const overlayOn = () => {
        if (typeof window.__biggyRoundTrip?.visible === 'function') {
          return window.__biggyRoundTrip.visible();
        }
        try {
          const stored = localStorage.getItem(ROUND_TRIP_KEY);
          return stored === null ? false : stored !== '0';
        } catch (_) { return false; }
      };
      const toggle = el('button', 'biggy-settings-session-control');
      toggle.type = 'button';
      toggle.id = 'biggySettingsRoundTripToggle';
      const syncToggle = () => {
        const on = overlayOn();
        toggle.textContent = `Round Trip: ${on ? 'On' : 'Off'}`;
        toggle.setAttribute('aria-pressed', on ? 'true' : 'false');
        toggle.title = on ? 'Hide the round trip overlay' : 'Show the round trip overlay';
        toggle.setAttribute('aria-label', toggle.title);
      };
      toggle.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        const next = !overlayOn();
        if (typeof window.__biggyRoundTrip?.setVisible === 'function') window.__biggyRoundTrip.setVisible(next);
        else {
          try { localStorage.setItem(ROUND_TRIP_KEY, next ? '1' : '0'); } catch (_) {}
        }
        syncToggle();
      });
      controls.appendChild(toggle);
      syncToggle();
    }
    if (!controls.querySelector('#biggySettingsDialogueToggle')) {
      const DIALOGUE_KEY = 'biggy:live-dialogue:v1';
      const dialogueOn = () => {
        if (typeof window.__biggyLiveDialogue?.isVisible === 'function') {
          return window.__biggyLiveDialogue.isVisible();
        }
        try {
          const stored = localStorage.getItem(DIALOGUE_KEY);
          return stored === null ? false : stored !== '0';
        } catch (_) { return false; }
      };
      const dialogue = el('button', 'biggy-settings-session-control');
      dialogue.type = 'button';
      dialogue.id = 'biggySettingsDialogueToggle';
      const syncDialogue = () => {
        const on = dialogueOn();
        dialogue.textContent = `Dialogue: ${on ? 'On' : 'Off'}`;
        dialogue.setAttribute('aria-pressed', on ? 'true' : 'false');
        dialogue.title = on ? 'Hide the live dialogue pane' : 'Show the live dialogue pane';
        dialogue.setAttribute('aria-label', dialogue.title);
      };
      dialogue.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        const next = !dialogueOn();
        if (typeof window.__biggyLiveDialogue?.setVisible === 'function') {
          window.__biggyLiveDialogue.setVisible(next, { userInitiated: true });
        }
        else {
          try { localStorage.setItem(DIALOGUE_KEY, next ? '1' : '0'); } catch (_) {}
          // Cached dialog script may lack the API; still hide the pane on Off.
          if (!next) document.getElementById('biggyLiveDialog')?.remove();
        }
        syncDialogue();
      });
      controls.appendChild(dialogue);
      syncDialogue();
    }
    return panel;
  }

  function closeVisiblePaCards() {
    // Closing the PA rail is a presentation action. Collapse every visible PA
    // surface but keep its models and session evidence available for another
    // category selection.
    document.querySelectorAll('.biggy-travel-dock').forEach((card) => {
      if (typeof card.__biggySetCollapsed === 'function') card.__biggySetCollapsed(true);
      else card.classList.add('is-collapsed');
    });
  }

  function closeBiggyLeftDialogs() {
    document.querySelector('#biggyProjectsPane [data-biggy-projects-close]')?.click();
    document.querySelector('#biggyProjectReviewDialog [data-biggy-project-dialog-close]')?.click();
    document.querySelectorAll('#mainChat.biggy-brand-iwo > .smedley-engineering-modal-backdrop').forEach((backdrop) => {
      const close = backdrop.querySelector('button[aria-label="Close"]');
      if (close) close.click();
      else backdrop.remove();
    });
  }

  function closeBiggyToolsSurfaces() {
    const rail = document.getElementById('biggyToolsRail');
    if (rail) rail.hidden = true;
    closeBiggyLeftDialogs();
    const tools = document.querySelector('#biggyHermesStrip .biggy-hermes-tools');
    if (tools) {
      tools.classList.remove('active');
      tools.setAttribute('aria-pressed', 'false');
    }
    syncArgusOrbMenuFromHermes();
  }

  async function closeBiggyHermesPanelSurfaces() {
    const main = document.querySelector('main.main');
    const strip = document.getElementById('biggyHermesStrip');
    const activePanel = main?.dataset.biggyHermesPanel;
    if (activePanel && typeof window.switchPanel === 'function') {
      try { await window.switchPanel('chat'); } catch (_) {}
    }
    if (main) delete main.dataset.biggyHermesPanel;
    strip?.querySelectorAll('.biggy-hermes-panel:not(.biggy-hermes-tools)').forEach((button) => {
      button.classList.remove('active');
      button.setAttribute('aria-pressed', 'false');
    });
    syncArgusOrbMenuFromHermes();
  }

  function setBiggyPaRailOpen(open, { closeCards = false } = {}) {
    const mainChat = document.getElementById('mainChat');
    const button = document.getElementById('biggyPaToggle');
    if (!mainChat) return false;
    const next = open === true;
    mainChat.classList.toggle('biggy-pa-rail-open', next);
    document.body.classList.toggle('biggy-pa-rail-open', next);
    if (button) {
      button.setAttribute('aria-expanded', next ? 'true' : 'false');
      button.classList.toggle('is-open', next);
      button.title = next ? 'Close personal assistant controls' : 'Open personal assistant controls';
      button.setAttribute('aria-label', button.title);
    }
    if (!next && closeCards) closeVisiblePaCards();
    return next;
  }

  function installPaRailToggle(mainChat) {
    const composer = document.getElementById('composerWrap');
    const box = document.getElementById('composerBox');
    if (!composer || !box || !mainChat) return null;
    let deck = document.getElementById('biggyPromptDeck');
    if (!deck) {
      deck = el('div', 'biggy-prompt-deck');
      deck.id = 'biggyPromptDeck';
      deck.setAttribute('data-testid', 'biggy-prompt-deck');
      box.insertAdjacentElement('beforebegin', deck);
    }
    if (box.parentElement !== deck) deck.appendChild(box);
    document.querySelectorAll('.biggy-pa-toggle').forEach((node) => node.remove());
    const button = el('button', 'biggy-pa-toggle');
    button.id = 'biggyPaToggle';
    button.type = 'button';
    button.textContent = 'PA';
    button.title = 'Open personal assistant controls';
    button.setAttribute('aria-label', button.title);
    const setOpen = (open, options = {}) => setBiggyPaRailOpen(open, options);
    button.addEventListener('click', async (event) => {
      event.preventDefault();
      const wasOpen = mainChat.classList.contains('biggy-pa-rail-open');
      if (!wasOpen) {
        closeBiggyToolsSurfaces();
        await closeBiggyHermesPanelSurfaces();
      }
      setOpen(!wasOpen, { closeCards: wasOpen });
    });
    deck.insertBefore(button, box);
    setOpen(false);
    return button;
  }

  function forceChromeLabels() {
    const title = document.getElementById('appTitlebarTitle');
    if (title && title.textContent.trim() !== BRAND) title.textContent = BRAND;

    const profileLabel = document.getElementById('profileChipLabel');
    if (profileLabel && profileLabel.textContent.trim().toLowerCase() === 'default') {
      profileLabel.textContent = 'biggy';
    }
    const titleProfile = document.getElementById('titlebarProfileLabel');
    if (titleProfile && titleProfile.textContent.trim().toLowerCase() === 'default') {
      titleProfile.textContent = 'biggy';
    }

    try {
      window._botName = BRAND;
      if (typeof S !== 'undefined' && S) {
        if (!S.activeProfile || S.activeProfile === 'default') {
          S.activeProfile = 'biggy';
          S.activeProfileIsDefault = false;
        }
      }
    } catch (_) {}

    const onboardingTitle = document.getElementById('onboardingTitle');
    if (onboardingTitle) {
      const next = brandVisibleText(onboardingTitle.textContent || '');
      if (next && next !== onboardingTitle.textContent) onboardingTitle.textContent = 'Welcome to Biggy';
      else if (/hermes/i.test(onboardingTitle.textContent || '')) onboardingTitle.textContent = 'Welcome to Biggy';
    }
    const onboardingLead = document.getElementById('onboardingLead');
    if (onboardingLead && /hermes/i.test(onboardingLead.textContent || '')) {
      onboardingLead.textContent =
        'A quick guided setup will check your Biggy install, choose a workspace and model, and optionally protect the app with a password.';
    }

    [
      'appTitlebarTitle',
      'offlineAutorefresh',
      'agentHealthTitle',
    ].forEach((id) => {
      const node = document.getElementById(id);
      if (!node || !node.firstChild || node.firstChild.nodeType !== Node.TEXT_NODE) {
        if (node && typeof node.textContent === 'string' && /hermes/i.test(node.textContent)) {
          node.textContent = brandVisibleText(node.textContent);
        }
        return;
      }
      const next = brandVisibleText(node.textContent);
      if (next !== node.textContent) node.textContent = next;
    });
  }

  // Biggy is the coordinator surface.  Replies supplied by the explicit
  // A.R.G.U.S. routes must retain their own author label instead of inheriting
  // Biggy's global assistant name from the shared renderer.
  function labelArgusResponses(root) {
    try {
      const messages = (typeof S !== 'undefined' && Array.isArray(S.messages)) ? S.messages : [];
      const scope = root && root.querySelectorAll ? root : document;
      scope.querySelectorAll('.assistant-segment[data-msg-idx]').forEach((segment) => {
        const idx = Number(segment.dataset.msgIdx);
        const message = Number.isFinite(idx) ? messages[idx] : null;
        const visible = String(segment.dataset.rawText || segment.textContent || '');
        const identity = String(message && message.assistant_identity || '').toLowerCase();
        const isArgus = !!(message && (
          identity === 'argus' || identity === 'jarvis'
          || message.ask_argus_hard_bind || message.argus_response
          || message.ask_argus_hard_bind || message.argus_response
          || message.ask_jarvis_hard_bind || message.jarvis_response
        ))
          || /^\s*(?:\*\*)?(?:A\.R\.G\.U\.S\.|Argus|Jarvis)\s*:/i.test(visible);
        if (!isArgus) return;
        const turn = segment.closest('.assistant-turn');
        const role = turn && turn.querySelector('.msg-role.assistant');
        if (!role) return;
        const name = role.querySelector('.msg-role-name');
        const icon = role.querySelector('.role-icon.assistant');
        // This function runs from a subtree MutationObserver. Assigning the
        // same textContent still emits a childList mutation in Chrome, so an
        // unconditional write here becomes a self-sustaining renderer loop.
        if (name && name.textContent !== 'A.R.G.U.S.') name.textContent = 'A.R.G.U.S.';
        if (icon && icon.textContent !== 'A') icon.textContent = 'A';
        if (turn && turn.dataset.responseAgent !== 'argus') turn.dataset.responseAgent = 'argus';
      });
    } catch (_) {}
  }

  function installArgusResponseLabels() {
    if (window.__biggyArgusResponseLabelsInstalled) return;
    window.__biggyArgusResponseLabelsInstalled = true;
    const root = document.getElementById('msgInner');
    if (!root) return;
    labelArgusResponses(root);
    new MutationObserver(() => labelArgusResponses(root)).observe(root, {
      childList: true,
      subtree: true,
    });
  }

  function removeCaduceus() {
    document.querySelectorAll('#emptyState .empty-logo').forEach((node) => node.remove());
  }

  function updateIdentityChip() {
    const meta = document.getElementById('biggyBrandMeta');
    const sub = document.getElementById('biggyBrandSubtitle');
    if (!meta && !sub) return;
    const model = state.model || '—';
    const provider = state.providerLabel || providerLabel(state.provider) || '—';
    const profile = state.profile || 'biggy';
    if (sub) sub.textContent = ROLE;
    if (meta) {
      meta.innerHTML =
        `<div><span>PROFILE</span> ${esc(profile)}</div>` +
        `<div><span>PROVIDER</span> ${esc(provider)}</div>` +
        `<div><span>MODEL</span> ${esc(model)}</div>`;
    }
  }

  function syncModelFromDom() {
    const sel = document.getElementById('modelSelect');
    if (!sel || !sel.value) return;
    if (!state.model || state.model === 'Unknown' || /claude|gpt-4|gpt-5|sonnet|opus/i.test(state.model)) {
      if (sel.value && !/unknown/i.test(sel.value)) state.model = sel.value;
    }
    const opt = sel.selectedOptions && sel.selectedOptions[0];
    const dataProvider = opt && (opt.getAttribute('data-provider') || opt.dataset.provider);
    if (dataProvider && (!state.provider || state.provider === 'Unknown')) {
      state.provider = dataProvider;
      state.providerLabel = providerLabel(dataProvider);
    }
  }

  async function jsonGet(path) {
    if (typeof window.api === 'function') return window.api(path);
    const response = await fetch(path, { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  async function proxyJson(path, options = {}) {
    const url = `${PTT_PROXY}${path}`;
    if (typeof window.api === 'function' && url.startsWith('/api/')) {
      return window.api(url, options);
    }
    const response = await fetch(url, { ...options, cache: 'no-store' });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${(await response.text()).slice(0, 300)}`);
    }
    return response.json();
  }

  // Confirmed 404 routes stay quarantined for this page; history and drafts remain intact.
  const unavailableGuiSessions = new Set();

  function isValidSessionId(value) {
    return typeof value === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/.test(value);
  }

  function readPersistedGuiSessionId() {
    try {
      const stored = localStorage.getItem(SESSION_STORAGE_KEY);
      if (isValidSessionId(stored) && !unavailableGuiSessions.has(stored)) return stored;
    } catch (_) {}
    return '';
  }

  function persistGuiSessionId(sid) {
    if (!isValidSessionId(sid) || unavailableGuiSessions.has(sid)) return;
    state.sessionId = sid;
    try {
      localStorage.setItem(SESSION_STORAGE_KEY, sid);
    } catch (_) {}
    // Never write the shared Hermes key — Biggy/Smedley must not cross-contaminate.
    document.body.dataset.sessionId = sid;
    document.documentElement.dataset.sessionId = sid;
  }

  function forgetUnavailableGuiSession(sid, { notify = true } = {}) {
    if (!isValidSessionId(sid)) return;
    const alreadyUnavailable = unavailableGuiSessions.has(sid);
    unavailableGuiSessions.add(sid);
    // Clear only this confirmed-dead routing pointer, never drafts or receipts.
    if (state.sessionId === sid) state.sessionId = '';
    try {
      if (localStorage.getItem(SESSION_STORAGE_KEY) === sid) localStorage.removeItem(SESSION_STORAGE_KEY);
    } catch (_) {}
    for (const element of [document.body, document.documentElement]) {
      if (element?.dataset?.sessionId === sid) delete element.dataset.sessionId;
    }
    if (notify && !alreadyUnavailable && typeof window.showToast === 'function') window.showToast(
      'Previous conversation is unavailable. Start a new conversation when needed. Your draft is preserved.',
      5000, 'info');
  }

  let savedGuiSessionRecoveryInFlight = false;
  async function recoverSavedGuiSession() {
    if (savedGuiSessionRecoveryInFlight || typeof S === 'undefined' || !S?._bootReady || S.session || S.busy || S.activeStreamId) return false;
    if (typeof _loadingSessionId !== 'undefined' && _loadingSessionId) return false;
    const sid = readPersistedGuiSessionId();
    if (!sid) return false;
    const generation = typeof _loadSessionGeneration === 'undefined' ? null : _loadSessionGeneration;
    const stillCurrent = () => !S.session && !S.busy && !S.activeStreamId && readPersistedGuiSessionId() === sid
      && (typeof _loadingSessionId === 'undefined' || !_loadingSessionId)
      && (generation === null || _loadSessionGeneration === generation);
    savedGuiSessionRecoveryInFlight = true;
    try {
      const response = await fetch(`/api/session?session_id=${encodeURIComponent(sid)}&messages=0&resolve_model=0`,
        { credentials: 'same-origin', cache: 'no-store' });
      if (!stillCurrent()) return false;
      if (response.status === 404) { forgetUnavailableGuiSession(sid); return false; }
      if (!response.ok) return false; // Auth/network errors do not invalidate a saved conversation.
      const payload = await response.json();
      if (!stillCurrent() || payload?.session?.session_id !== sid || payload.session.profile !== PROFILE_ID) return false;
      const reload = typeof window.loadSession === 'function' ? window.loadSession
        : (typeof loadSession === 'function' ? loadSession : null);
      if (!reload) return false;
      await reload(sid, { force: true, preserveActiveInput: true, passiveBootRestore: true, skipProfileResolve: true });
      if (S.session?.session_id === sid && typeof window.__biggyPresentCleanHomeAtBoot === 'function') {
        window.__biggyPresentCleanHomeAtBoot({ reason: 'saved-session-recovery' });
      }
      return S.session?.session_id === sid;
    } catch (_) { return false; }
    finally { savedGuiSessionRecoveryInFlight = false; }
  }
  window.__biggyRecoverSavedSession = recoverSavedGuiSession;
  window.__biggyForgetUnavailableSession = forgetUnavailableGuiSession;

  function currentHermesSessionId() {
    try {
      if (typeof S !== 'undefined' && S && S.session && S.session.session_id) {
        const sid = String(S.session.session_id);
        if (unavailableGuiSessions.has(sid)) return '';
        if (isValidSessionId(sid)) return sid;
      }
    } catch (_) {}
    // Once boot has settled, an unloaded conversation is not an active routing target.
    if (typeof S !== 'undefined' && S?._bootReady && !S.session) return '';
    try {
      const activeRow = document.querySelector('.session-item.active[data-sid]');
      const activeSid = activeRow && activeRow.dataset && activeRow.dataset.sid;
      if (isValidSessionId(activeSid)) return activeSid;
    } catch (_) {}
    if (isValidSessionId(state.sessionId)) return state.sessionId;
    return readPersistedGuiSessionId();
  }

  // Explicit Chief Open only; do not restore a persisted/sidebar conversation.
  let chiefParentPreparation = null;
  window.biggyPrepareChiefParent = function biggyPrepareChiefParent() {
    if (chiefParentPreparation) return chiefParentPreparation;
    const qualify = () => {
      if (typeof S === 'undefined' || !S || S.activeProfile !== 'biggy') throw new Error('Select the Biggy profile before opening Chief.');
      if (S.busy || S.activeStreamId || S.session?.active_stream_id || S.session?.is_streaming || S.session?.pending_user_message) throw new Error('Wait for the current Biggy conversation before opening Chief.');
      if (S.session) {
        if (S.session.profile !== 'biggy' || S.session.read_only || S.session.readonly || !S.session.session_id) throw new Error('The current conversation is not a writable Biggy parent.');
        return String(S.session.session_id);
      }
      return '';
    };
    const task = Promise.resolve().then(async () => {
      const existing = qualify();
      if (existing) return existing;
      if (S._bootReady === false) throw new Error('Biggy is still loading. Reopen Chief after loading finishes.');
      if ((Array.isArray(S.pendingFiles) && S.pendingFiles.length) || window._hasPendingSelections?.() || (Array.isArray(S.messages) && S.messages.length) || (Array.isArray(S.toolCalls) && S.toolCalls.length)) throw new Error('Keep the current Biggy draft and context; prepare its conversation before opening Chief.');
      if (typeof newSession !== 'function') throw new Error('Biggy conversation preparation is unavailable.');
      // Existing New Conversation path, no worktree, previous cancellation,
      // dummy message, model dispatch, history restore or explicit Home reset.
      try { await newSession(false, { worktree:false }); }
      catch (_) { if (!qualify()) throw new Error('Biggy could not prepare the conversation. Nothing was sent.'); }
      const sid = qualify();
      if (!sid) throw new Error('Biggy did not prepare a conversation. Nothing was sent.');
      return sid;
    });
    chiefParentPreparation = task;
    const clear = () => { if (chiefParentPreparation === task) chiefParentPreparation = null; };
    task.then(clear, clear);
    return task;
  };

  function diagnosticsEnabled() {
    try {
      const params = new URLSearchParams(location.search || '');
      if (params.get('hermes_gui_debug') === '1' || params.get('debug') === '1') return true;
    } catch (_) {}
    try {
      return localStorage.getItem(DIAG_FLAG_KEY) === '1';
    } catch (_) {}
    return false;
  }

  function setDiagnosticsEnabled(on) {
    try {
      if (on) localStorage.setItem(DIAG_FLAG_KEY, '1');
      else localStorage.removeItem(DIAG_FLAG_KEY);
    } catch (_) {}
  }

  function pttIdentityPayload(extra) {
    const sid = currentHermesSessionId();
    const correlationId = `gui-${GUI_ID}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
    return Object.assign({
      session_id: sid,
      client_id: PTT_CLIENT_ID,
      gui_id: GUI_ID,
      profile_id: PROFILE_ID,
      correlation_id: correlationId,
      instance: PTT_INSTANCE,
    }, extra || {});
  }

  function acceptPttCompletion(status) {
    const eventGui = String(status.completion_gui_id || status.gui_id || status.completion_instance || '').trim().toLowerCase();
    const completionSid = String(status.completion_session_id || '').trim();
    const completionInstance = String(status.completion_instance || '').trim().toLowerCase();
    if (!eventGui || (eventGui !== GUI_ID && eventGui !== PTT_INSTANCE)) return false;
    if (completionInstance && completionInstance !== PTT_INSTANCE && completionInstance !== GUI_ID) return false;
    if (!isValidSessionId(completionSid)) return false;
    return true;
  }

  async function ensureGuiSession() {
    if (sessionEnsurePromise) return sessionEnsurePromise;
    sessionEnsurePromise = (async () => {
      let sid = currentHermesSessionId();
      if (isValidSessionId(sid)) {
        persistGuiSessionId(sid);
        return sid;
      }
      const persisted = readPersistedGuiSessionId();
      if (persisted) {
        const loadSess = (typeof window.loadSession === 'function')
          ? window.loadSession
          : (typeof loadSession === 'function' ? loadSession : null);
        if (loadSess) {
          try {
            await loadSess(persisted, {
              force: true,
              externalRefreshReason: 'gui-session-restore',
              guiId: GUI_ID,
            });
          } catch (_) {}
          sid = currentHermesSessionId();
          if (isValidSessionId(sid)) {
            persistGuiSessionId(sid);
            return sid;
          }
        }
      }
      const mint = (typeof window.newSession === 'function')
        ? window.newSession
        : (typeof newSession === 'function' ? newSession : null);
      if (mint) {
        try {
          await mint(false, { worktree: false });
        } catch (_) {}
        sid = currentHermesSessionId();
        if (isValidSessionId(sid)) {
          persistGuiSessionId(sid);
          return sid;
        }
      }
      try {
        const created = typeof window.api === 'function'
          ? await window.api('/api/session/new', {
              method: 'POST',
              body: JSON.stringify({ profile: PROFILE_ID, worktree: false }),
            })
          : await fetch('/api/session/new', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              cache: 'no-store',
              body: JSON.stringify({ profile: PROFILE_ID, worktree: false }),
            }).then(async (r) => {
              if (!r.ok) throw new Error(`HTTP ${r.status}`);
              return r.json();
            });
        const createdSid = created && (created.session_id || (created.session && created.session.session_id));
        if (isValidSessionId(createdSid)) {
          const loadSess = (typeof window.loadSession === 'function')
            ? window.loadSession
            : (typeof loadSession === 'function' ? loadSession : null);
          if (loadSess) {
            try {
              await loadSess(createdSid, {
                force: true,
                externalRefreshReason: 'gui-session-mint',
                guiId: GUI_ID,
              });
            } catch (_) {}
          }
          persistGuiSessionId(createdSid);
          return createdSid;
        }
      } catch (_) {}
      return '';
    })();
    try {
      return await sessionEnsurePromise;
    } finally {
      sessionEnsurePromise = null;
    }
  }

  function collectGuiDiagnosticsText() {
    const sid = currentHermesSessionId() || '(none)';
    const backend = location.origin;
    const channel = PTT_PROXY + '/ptt/status';
    const cssHref = (() => {
      try {
        const sheet = [...document.styleSheets].map((s) => s.href).find((h) => h && h.includes('biggy-brand.css'));
        return sheet ? sheet.split('/').pop() : 'biggy-brand.css?missing';
      } catch (_) {
        return 'biggy-brand.css?unknown';
      }
    })();
    if (isValidSessionId(sid)) persistGuiSessionId(sid);
    return (
      `guiId=${GUI_ID} build=${BUILD_ID} profile=${state.profile || PROFILE_ID} profileId=${PROFILE_ID} ` +
      `css=${cssHref} channel=${channel} backend=${backend} sessionId=${sid}`
    );
  }

  function stampGuiIdentity() {
    document.body.dataset.guiId = GUI_ID;
    document.body.dataset.profileId = PROFILE_ID;
    document.documentElement.dataset.guiId = GUI_ID;
    document.documentElement.dataset.profileId = PROFILE_ID;
    document.body.dataset.biggyBuildId = BUILD_ID;
    // Keep machine-readable diagnostics without a visible overlay.
    document.body.dataset.guiDiagnostics = collectGuiDiagnosticsText();
  }

  function ensureGuiDiagnosticsOverlay() {
    let wrap = document.getElementById('biggyGuiDiagnostics');
    if (wrap) return wrap;
    wrap = el('details', 'biggy-gui-diagnostics');
    wrap.id = 'biggyGuiDiagnostics';
    // Keep above background chrome but below composer/tool panels (z-index < typical drawers).
    wrap.style.cssText = 'position:fixed;left:8px;bottom:max(12px, env(safe-area-inset-bottom, 0px));z-index:20;max-width:min(42vw,380px);max-height:28vh;overflow:auto;pointer-events:auto;';
    const summary = el('summary', 'biggy-gui-diagnostics-summary', 'Diagnostics');
    summary.style.cssText = 'cursor:pointer;list-style:none;padding:4px 8px;border:1px solid #3a4657;border-radius:6px;background:rgba(13,17,23,.72);color:#8aa4c0;font:11px/1.2 ui-monospace,monospace;';
    const body = el('pre', 'biggy-gui-diagnostics-body');
    body.id = 'biggyGuiDiagnosticsBody';
    body.style.cssText = 'margin:4px 0 0;padding:6px 8px;border:1px solid #3a4657;border-radius:6px;background:rgba(13,17,23,.92);color:#9ecbff;font:11px/1.35 ui-monospace,monospace;white-space:pre-wrap;';
    wrap.appendChild(summary);
    wrap.appendChild(body);
    wrap.addEventListener('toggle', () => {
      setDiagnosticsEnabled(wrap.open);
      if (!wrap.open) {
        wrap.remove();
      } else {
        refreshGuiDiagnostics();
      }
    });
    document.body.appendChild(wrap);
    return wrap;
  }

  function installGuiDiagnostics() {
    stampGuiIdentity();
    // Production default: no overlay DOM at all.
    if (!diagnosticsEnabled()) {
      const stale = document.getElementById('biggyGuiDiagnostics');
      if (stale) stale.remove();
      return;
    }
    const wrap = ensureGuiDiagnosticsOverlay();
    wrap.hidden = false;
    wrap.open = true;
    refreshGuiDiagnostics();
  }

  function refreshGuiDiagnostics() {
    stampGuiIdentity();
    if (!diagnosticsEnabled()) {
      const stale = document.getElementById('biggyGuiDiagnostics');
      if (stale) stale.remove();
      return;
    }
    const wrap = ensureGuiDiagnosticsOverlay();
    const body = document.getElementById('biggyGuiDiagnosticsBody');
    if (!wrap || !body) return;
    body.textContent = collectGuiDiagnosticsText();
  }

  function installDiagnosticsHotkey() {
    if (window.__biggyDiagHotkey) return;
    window.__biggyDiagHotkey = true;
    let clicks = 0;
    let timer = null;
    document.addEventListener('click', (event) => {
      if (!event.altKey) return;
      const target = event.target;
      if (!(target instanceof Element)) return;
      if (!target.closest('.biggy-argus-reactor, #biggyIdentity')) return;
      clicks += 1;
      clearTimeout(timer);
      timer = setTimeout(() => { clicks = 0; }, 900);
      if (clicks < 3) return;
      clicks = 0;
      const next = !diagnosticsEnabled();
      setDiagnosticsEnabled(next);
      installGuiDiagnostics();
    }, true);
  }

  function installPttBridge(header) {
    if (pttInstalled || !header) return;
    if (!window.BiggyVoiceSelection) {
      loadBiggySharedAsset('script', `/static/biggy-voice-selection.js?v=${encodeURIComponent(BUILD_ID)}-selection-0bfd54748298db68`)
        .then(() => installPttBridge(header)).catch(() => {
          const note = header.querySelector('#biggyHeaderNote');
          if (note) note.textContent = 'Pedal selection controls could not load. No conversation was linked.';
        });
      return;
    }
    const ptt = header.querySelector('#biggyPtt');
    const routeBtn = header.querySelector('#biggyAudioRoute');
    const note = header.querySelector('#biggyHeaderNote');
    if (!ptt || !routeBtn) return;
    pttInstalled = true;

    const SESSION_REPOST_INTERVAL_MS = 10000;
    let nextSelectionRenewAt = 0;
    let lastCompletionTimestamp = 0;
    let completionBaselineEstablished = false;
    let progressHydrationPromise = null;
    let lastProgressHydrationAt = 0;
    let routePending = false;
    let pttPollInFlight = false;
    let speechMeterPollInFlight = false;
    let speechMeterKnownGeneration = '';

    function applyAudioRouteStatus(status) {
      const routeKnown = ['room', 'headset'].includes(String(status.active_route || '').toLowerCase());
      const changing = !!status.route_switching || routePending;
      const selectedHeadset = String(status.desired_route || status.active_route || '').toLowerCase() === 'headset';
      recordRailEvidence(routeBtn, status.pedal_alive === true && routeKnown && !changing && (!selectedHeadset || status.headset_available === true),
        changing ? 'Audio route is switching.' : !routeKnown ? 'Audio route is not reported.' : status.pedal_alive !== true ? 'Existing pedal/route service is not connected.' : selectedHeadset && status.headset_available !== true ? 'Selected headset is not connected.' : status.output_muted ? 'Route control responds; output is intentionally muted. Physical playback is not tested.' : 'Existing route control reports the selected route available; physical playback is not tested.');
      const active = String(status.active_route || 'room').toLowerCase();
      const desired = String(status.desired_route || active).toLowerCase();
      const muted = !!status.output_muted;
      routeBtn.dataset.outputMuted = String(muted);
      const switching = !!status.route_switching || routePending;
      const headsetAvailable = !!status.headset_available;
      const shownRoute = (switching ? desired : active) === 'headset' ? 'headset' : 'room';
      routeBtn.textContent = muted ? 'MUTE' : shownRoute.toUpperCase();
      routeBtn.title = muted
        ? `Audio muted; ${shownRoute} route retained. Click for Room.`
        : `Audio route: ${shownRoute}. Click for ${shownRoute === 'room' ? 'Headset' : 'Mute'}.`;
      routeBtn.classList.remove('ok', 'active', 'down', 'muted');
      if (!status.pedal_alive) {
        routeBtn.classList.add('down');
      } else if (muted) {
        routeBtn.classList.add('muted');
        if (note) note.textContent = 'Biggy and A.R.G.U.S. speech muted.';
      } else if (switching) {
        routeBtn.classList.add('active');
        if (note) note.textContent = `Switching to ${desired === 'headset' ? 'Headset' : 'Room'}…`;
      } else if (desired === 'headset' && !headsetAvailable) {
        routeBtn.classList.add('down');
        if (note) note.textContent = 'Headset is not connected to Smedley.';
      } else {
        routeBtn.classList.add('ok');
        if (note && /^(?:Switching to (?:Headset|Room)…|Biggy and A\.R\.G\.U\.S\. speech muted\.)$/.test(note.textContent || '')) {
          note.textContent = '';
        }
      }
    }

    routeBtn.addEventListener('click', async () => {
      if (routePending) return;
      let status;
      try {
        status = await proxyJson('/ptt/status');
      } catch (_) {
        if (note) note.textContent = 'PTT sidecar offline.';
        return;
      }
      const active = String(status.active_route || 'room').toLowerCase();
      const muted = !!status.output_muted;
      const target = muted ? 'room' : (active === 'headset' ? 'mute' : 'headset');
      if (target === 'headset' && !status.headset_available) {
        if (note) note.textContent = 'Headset is not connected to Smedley.';
        applyAudioRouteStatus(status);
        return;
      }
      routePending = true;
      applyAudioRouteStatus({ ...status, route_switching: true });
      try {
        await proxyJson('/ptt/audio-route', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ route: target }),
        });
      } catch (_) {
        if (note) note.textContent = 'Audio route request failed.';
      } finally {
        routePending = false;
      }
    });

    const PTT_INSTANCE = 'biggy';
    let pttDeviceAlive = false, pttDeviceBusy = false, pttRouteReady = false, pttAudioRouteReady = false;
    let selection = null;
    function paintPttReadiness() {
      const connected = pttRouteReady && !!selection?.controllerId && selection.stream?.readyState === 1
        && selection.controlCurrent(selection.stream, selection.receipt);
      const ready = connected && pttDeviceAlive && !pttDeviceBusy && pttAudioRouteReady;
      ptt.dataset.pttReadiness = ready ? 'ready' : pttDeviceBusy ? 'busy' : !pttDeviceAlive ? 'unavailable' : 'link';
      ptt.classList.remove('ok', 'active', 'down', 'ptt-pending');
      ptt.classList.add(ready ? 'ok' : !pttDeviceAlive ? 'down' : 'ptt-pending');
      const connecting = ['preparing', 'linking', 'awaiting_controller', 'controller_unavailable', 'route_selected'].includes(selection?.state);
      ptt.textContent = pttDeviceBusy ? 'PTT · Busy' : connected ? 'PTT · Linked' : connecting ? 'PTT · Connecting' : 'PTT · Link';
    }

    function applyPttStatus(status) {
      recordRailEvidence(ptt, status.pedal_alive === true,
        status.pedal_alive === true ? 'Existing status reports the foot pedal connected. This is a pedal-status function, not microphone/transcription verification.' : 'Existing status reports the foot pedal disconnected.');
      window.__biggyRoundTrip?.ptt(status, currentHermesSessionId(), existingLiveTranscript());
      const pedalAlive = !!status.pedal_alive;
      const phase = String(status.phase || 'idle');
      serverPttSpeaking = phase === 'speaking';
      window.__biggyServerAudioActive = serverPttSpeaking || serverSpeechMeterActive;
      const phaseInstance = String(status.ptt_instance || '');
      const ours = !phaseInstance || phaseInstance === PTT_INSTANCE;
      const busy = pedalAlive && ours && ['listening', 'processing', 'speaking'].includes(phase);
      pttDeviceAlive = pedalAlive; pttDeviceBusy = busy;
      const route = String(status.active_route || '').toLowerCase();
      pttAudioRouteReady = ['room', 'headset'].includes(route) && !status.route_switching && !status.output_muted
        && (route !== 'headset' || status.headset_available === true);
      paintPttReadiness();
      // Speech may be owned by the server-side Alistar queue even when the
      // physical pedal sidecar is not reporting alive.  The orb follows the
      // authoritative speaking phase, not pedal connectivity.
      biggyPttPhase = ours ? phase : 'idle';
      if (ours && phase === 'speaking') {
        setArgusOrbState('speaking', 'Alistar voice active');
      } else {
        if (ours && phase === 'processing') stopArgusSpeechPulse();
        // A server-owned Alistar utterance is governed by the real audio
        // envelope. An idle pedal/status tick must not cancel that pulse, and
        // health is polled only when activity ends, not on every PTT tick.
        syncBiggyOrbActivity();
      }
      applyAudioRouteStatus(status);
    }

    let serverSpeechMeterActive = false;
    let serverPttSpeaking = false;
    async function pollArgusSpeechMeter() {
      if (document.hidden || speechMeterPollInFlight) return;
      speechMeterPollInFlight = true;
      try {
        const suffix = speechMeterKnownGeneration
          ? `?generation=${encodeURIComponent(speechMeterKnownGeneration)}`
          : '';
        const meter = await proxyJson(`/ptt/speech-meter${suffix}`);
        serverSpeechMeterActive = meter?.active === true;
        window.__biggyServerAudioActive = serverPttSpeaking || serverSpeechMeterActive;
        if (meter && meter.active) {
          const generation = String(meter.generation || '');
          if (Array.isArray(meter.envelope) && meter.envelope.length) {
            startArgusSpeechPulse(meter);
            speechMeterKnownGeneration = generation;
          }
          setArgusOrbSpeaker(generation);
          setArgusOrbState('speaking', 'Alistar voice active');
        } else {
          speechMeterKnownGeneration = '';
          setArgusOrbSpeaker('');
          if (argusSpeechPulseSignature) {
            stopArgusSpeechPulse();
            if (!argusOrbFlight) pollArgusHealth().catch(() => {});
          }
        }
      } catch (_) {
        // A transient status miss must not jerk the orb out of a real utterance.
        // The audio-duration guard in renderArgusSpeechFrame still guarantees
        // cleanup if the sidecar disappears during playback.
      } finally {
        speechMeterPollInFlight = false;
      }
    }

    function selectionContext() {
      const session = typeof S !== 'undefined' ? S?.session : null;
      return {
        session_id: String(session?.session_id || ''),
        profile: String((typeof S !== 'undefined' && S?.activeProfile) || session?.profile || '').toLowerCase(),
        writable: !!session && String(session.profile || '').toLowerCase() === PROFILE_ID
          && !session.read_only && !session.readonly && !session.is_read_only
          && currentHermesSessionId() === String(session.session_id || ''),
        title: String(session?.title || session?.session_id || ''),
      };
    }
    const selectionStorageKey = `hermes-ptt-selection:${GUI_ID}`;
    selection = new window.BiggyVoiceSelection({
      clientId: PTT_CLIENT_ID,
      now: () => Date.now(),
      context: selectionContext,
      load: () => JSON.parse(sessionStorage.getItem(selectionStorageKey) || 'null'),
      save: (value) => value ? sessionStorage.setItem(selectionStorageKey, JSON.stringify(value)) : sessionStorage.removeItem(selectionStorageKey),
      api: (operation, body) => window.api(`/api/biggy/realtime/${operation}`, {
        retries: 0, timeoutMs: 8000, timeoutToast: false,
        ...(body ? { method: 'POST', body: JSON.stringify(body) } : {}),
      }),
      events: (receipt, handlers) => {
        const stream = new EventSource(`/api/biggy/realtime/selection-events?client_id=${encodeURIComponent(PTT_CLIENT_ID)}&epoch=${encodeURIComponent(receipt.epoch)}`, { withCredentials: true });
        const receive = (callback) => (event) => { try { callback(JSON.parse(event.data)); } catch (_) { selection.diagnostic('controller_event_invalid'); } };
        stream.addEventListener('controller_ready', receive(handlers.ready));
        stream.addEventListener('biggy_physical_intent', receive(handlers.intent));
        stream.addEventListener('biggy_physical_upload', receive(handlers.upload));
        stream.onerror = handlers.error;
        return stream;
      },
      preparePhysical: async (intent) => {
        const kind = window.BiggyCapture?.kind();
        if ((kind && kind !== 'api_voice') || window._micActive
            || (typeof window._voiceModeActive === 'function' && window._voiceModeActive())) return false;
        if (window.BiggyRealtime?.preparePhysicalPress) {
          const serial=window.__biggyPromptSelectionSerial?.();
          const prepared=await window.BiggyRealtime.preparePhysicalPress(intent);
          if(prepared && window.__biggyPromptSelectionSerial?.()===serial) rememberPhysicalDocumentIntent(intent,()=>selection.receipt?.session_id===intent.session_id
            &&selection.receipt?.epoch===intent.selection_epoch&&selection.controllerId===intent.controller_id
            &&selection.env.clientId===intent.client_id&&selectionContext().session_id===intent.session_id);
          return prepared;
        }
        return !kind && !!window.BiggyCapture && !window.BiggyCapture.busy()
          && !(typeof window._gptVoiceMicLive === 'function' && window._gptVoiceMicLive());
      },
      uploadAcknowledged: (receipt) => window.__biggyRoundTrip?.physicalReleased?.(receipt),
      changed: ({ state: linkState, receipt, observed, controllerId, context, reason, eligible }) => {
        const linked = ['linked', 'input_busy'].includes(linkState) && receipt?.session_id === context.session_id;
        pttRouteReady = linkState === 'linked' && linked && !!controllerId;
        paintPttReadiness();
        ptt.dataset.selectionState = linkState;
        // paintPttReadiness owns the single-dot label and strict ready color.
        const known = observed || receipt;
        const expiry = known?.expires_at ? new Date(known.expires_at * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '';
        const owner = known?.client_id ? (known.client_id === PTT_CLIENT_ID ? 'this browser' : 'another browser') : '';
        const target = known?.session_id ? `${known.session_id} · ${owner}${expiry ? ` · expires ${expiry}` : ''}` : known ? 'No server pedal target selected' : 'Server pedal target unconfirmed';
        ptt.title = `Server pedal target: ${target}. Visible conversation: ${context.title || 'none'}. ${linked && controllerId ? 'Controller connected.' : 'Explicit link and connected controller required.'}`;
        ptt.setAttribute('aria-label', linked ? `Pedal linked to ${context.title || context.session_id}; expires ${expiry}` : 'Link pedal to selected conversation');
        if (!note) return;
        if (linked && linkState !== 'input_busy') {
          if (note.dataset.pedalSelection === 'true') { note.textContent = ''; delete note.dataset.pedalSelection; }
        } else {
          note.dataset.pedalSelection = 'true';
          note.textContent = linkState === 'input_busy' ? 'Another microphone or voice turn is active. Stop it before pressing the pedal; this press was not admitted.'
            : linkState === 'preparing' ? 'Preparing a new Biggy conversation for this explicit pedal link…'
            : linkState === 'linking' ? 'Linking pedal to the selected conversation…'
            : !eligible ? 'Select a writable Biggy conversation, then click PTT to link the pedal.'
            : ['conflict', 'revoked'].includes(linkState) ? 'Pedal selection changed or was revoked. Review the selected conversation, then click PTT to link it explicitly.'
            : linkState === 'expired' ? 'Pedal selection expired. Click PTT to link the intended conversation again.'
            : linkState === 'presence_unknown' ? 'Pedal link presence is unconfirmed. No input was resent.'
            : ['awaiting_controller', 'controller_unavailable', 'route_selected'].includes(linkState) ? 'Pedal target is selected; its browser controller is not ready. Physical input will be refused until connected.'
            : linkState === 'disconnect_unconfirmed' ? 'Pedal disconnect was not confirmed. Audio ownership was not changed.'
            : 'Pedal is not linked to this selection. Click PTT to link the intended conversation.';
          note.textContent += ` Server target: ${target}.`;
          if (reason) note.title = reason;
        }
      },
    });
    void selection.observe();
    window.addEventListener('pagehide', () => selection.closeController());
    window.addEventListener('pageshow', () => { nextSelectionRenewAt = 0; syncActiveSession().catch(() => {}); });
    window.__biggyCreateSelectionIntent = (event, options) => selection.createIntent(event, options);
    window.__biggyPromptSelectionSerial = () => selection.serial;
    window.__biggyVoiceSelectionDiagnostics = () => selection.diagnostics();
    window.__biggyLinkSelectedPttSession = (intent) => selection.select(intent);
    window.__biggySelectionContextChanged = () => selection.changed();
    let pttHomePreparation = null;
    async function linkPttFromGesture(event) {
      if (event?.isTrusted !== true) return false;
      const explain = text => { if (typeof showToast === 'function') showToast(text, 6000, 'error'); };
      if (selection.inFlight || pttHomePreparation) { explain('Pedal link preparation is already pending. Wait for its result.'); return false; }
      if (selection.eligible()) {
        if (selection.state === 'linked' && selection.controllerId && selection.receipt?.session_id === selectionContext().session_id) return true;
        const intent = selection.createIntent(event, {session_id:selectionContext().session_id, kind:'pedal-link'});
        const accepted = await selection.select(intent);
        if (!accepted) explain(selection.reason || 'Pedal link is unconfirmed. Review this conversation and click PTT again; no input was sent.');
        return accepted;
      }
      const emptyHome = () => typeof S !== 'undefined' && S && !S.session
        && S._bootReady === true && String(S.activeProfile || '').toLowerCase() === PROFILE_ID
        && !S.busy && !S.activeStreamId && !(S.messages || []).length && !(S.toolCalls || []).length
        && !(S.pendingFiles || []).length && !String(document.getElementById('msg')?.value || '').trim()
        && !window._hasPendingSelections?.();
      if (!emptyHome() || typeof newSession !== 'function'
          || (typeof _newSessionInFlight !== 'undefined' && _newSessionInFlight)
          || (typeof _loadingSessionId !== 'undefined' && _loadingSessionId)) {
        explain('Select a writable Biggy conversation, or clear the new HOME draft before clicking PTT to prepare and link it.'); return false;
      }
      const profile = S.activeProfile, defaultWorkspace = S._profileDefaultWorkspace;
      const loadGeneration = typeof _loadSessionGeneration === 'undefined' ? null : _loadSessionGeneration;
      const intent = selection.createIntent(event, {kind:'pedal-home-link'});
      let adoptedSid = '';
      const sameHome = () => emptyHome() && S.activeProfile === profile && S._profileDefaultWorkspace === defaultWorkspace
        && !S._profileSwitchWorkspace && (typeof _loadSessionGeneration === 'undefined' ? null : _loadSessionGeneration) === loadGeneration
        && selection.intent === intent && selection.serial === intent.serial && Date.now() - intent.at <= 30000;
      const createdWritable = created => created && isValidSessionId(created.session_id)
        && created.profile === PROFILE_ID && created.read_only === false && !created.readonly && !created.is_read_only
        && Array.isArray(created.messages) && created.messages.length === 0;
      selection.publish('preparing'); ptt.disabled = true;
      pttHomePreparation = (async () => {
        await newSession(false, {
          worktree:false, selectionIntent:intent,
          shouldAdoptNewSession: created => sameHome() && createdWritable(created),
          onAdoptedNewSession: created => { if (createdWritable(created)) adoptedSid = String(created.session_id); }
        });
        // newSession binds this original trusted intent before returning. Do
        // not select again, adopt another SID, or recover a previous chat.
        if (!adoptedSid || S.activeProfile !== profile || selectionContext().session_id !== adoptedSid
            || !selection.valid(selection.receipt) || selection.receipt.session_id !== adoptedSid) {
          if (selection.serial === intent.serial) explain(selection.reason || 'Conversation preparation or pedal link was not confirmed. No input was sent; review the current conversation before linking again.');
          return false;
        }
        return true;
      })();
      try { return await pttHomePreparation; }
      catch (error) {
        if (selection.serial === intent.serial && S.activeProfile === profile) explain(error?.message || 'Pedal link preparation failed. No input was sent.');
        return false;
      } finally { pttHomePreparation = null; ptt.disabled = false; }
    }
    ptt.addEventListener('click', linkPttFromGesture);

    async function syncActiveSession() {
      selection.changed();
      // Do not start the renewal throttle before the selected conversation has
      // hydrated: that can leave the previous page's dead controller registered
      // for ten seconds after a new page opens. Reattach only this page's exact
      // retained selection; the server revalidates session, client and epoch.
      if (!selection.eligible()) { nextSelectionRenewAt = 0; return false; }
      const receipt = selection.receipt;
      if (receipt && receipt.session_id === selectionContext().session_id
          && !selection.stream && !selection.controllerId && !selection.inFlight && !selection.intent)
        selection.connectController();
      const now = Date.now();
      if (now < nextSelectionRenewAt) return selection.state === 'linked';
      nextSelectionRenewAt = now + SESSION_REPOST_INTERVAL_MS;
      return selection.renew();
    }

    async function bindVisibleSession(sessionId, { fresh = false, selectionIntent = null } = {}) {
      const sid = String(sessionId || '').trim();
      if (!isValidSessionId(sid) || sid !== selectionContext().session_id) return false;
      if (fresh) {
        completionMessages = [];
        completionMessagesSessionId = '';
        if (typeof liveTurn !== 'undefined' && liveTurn) liveTurn.begin([]);
        const lane = document.getElementById('biggyArgusConversationLane');
        if (lane) delete lane.dataset.signature;
        renderArgusConversationLane();
      }
      if (selectionIntent) return selection.select(selectionIntent);
      return syncActiveSession();
    }
    window.__biggyBindVisibleSession = bindVisibleSession;

    async function hydratePttSessionMessages(sessionId, reason, { includeVisuals = false, floorTs = 0 } = {}) {
      const sid = String(sessionId || '').trim();
      if (!isValidSessionId(sid)) return false;
      const visibleSid = currentHermesSessionId();
      if (isValidSessionId(visibleSid) && sid !== visibleSid) return false;
      let epoch = liveTurn.serial();
      try {
        const url = `/api/session?session_id=${encodeURIComponent(sid)}`
          + '&messages=1&msg_limit=24&resolve_model=0';
        const response = await fetch(url, {
          credentials: 'same-origin',
          cache: 'no-store',
          headers: { 'X-Biggy-Completion-Reason': String(reason || 'ptt-completion') },
        });
        if (!response.ok) throw new Error(`completion hydration HTTP ${response.status}`);
        const payload = await response.json();
        if (currentHermesSessionId() !== sid) return false;
        const session = payload && payload.session;
        const messages = session && Array.isArray(session.messages) ? session.messages : null;
        if (!messages) throw new Error('completion hydration returned no messages');
        if (epoch !== liveTurn.serial()) return false;
        if (regressesPhysicalPresentation(sid, messages)) return false;
        if (isHomeDismissedTurn(messages, sid)) return true;
        adoptServerLiveTurn(messages, sid);
        epoch = liveTurn.serial();
        const accepted = (!liveTurn.bound() && floorTs > 0)
          ? {
              stale: epoch !== liveTurn.serial(),
              messages: messages.filter((message) => Number(message && message.timestamp || 0) >= floorTs),
            }
          : liveTurn.accept(messages, epoch);
        if (accepted.stale || !accepted.messages.length) {
          renderArgusConversationLane();
          return false;
        }
        completionMessages = accepted.messages;
        completionMessagesSessionId = sid;
        persistGuiSessionId(sid);
        // A completed PTT/Biggy Voice turn is a new conversation, even if the
        // HOME button hid older dialogs. Reveal the new prompt/final together.
        const lane = ensureArgusConversationLane();
        if (lane) delete lane.dataset.homeHidden;
        // Pedal turns arrive through /api/chat and never execute messages.js's
        // direct response hook.  Apply the completed turn once at this shared
        // session boundary, before transcript/card reconciliation.
        const latestAssistant = includeVisuals
          ? [...accepted.messages].reverse().find((message) => message
              && message.role === 'assistant'
              && !(message.ask_argus_pending || message.ask_jarvis_pending))
          : null;
        renderArgusConversationLane();
        // Text is the first visible final-state owner. Let the browser paint
        // it before the camera starts its retrieval focus transition.
        if (latestAssistant && isGalaxyTraceEligibleMessage(latestAssistant)
            && galaxyTraceCitation(latestAssistant)) {
          requestAnimationFrame(() => requestAnimationFrame(() => {
            const owner=reason==='ptt-completion'?capturePhysicalDocumentCompletion(sid,latestAssistant,epoch):null;
            window.__biggyHandleDocumentResult(latestAssistant,owner);
          }));
        }
        if (includeVisuals && typeof window.__biggyHandoffTravelVisualsFromMessages === 'function') {
          await window.__biggyHandoffTravelVisualsFromMessages(
            accepted.messages,
            null,
            { liveCompletion: true },
          );
          const latest = [...accepted.messages].reverse().find((message) => message
            && message.role === 'assistant'
            && !(message.ask_argus_pending || message.ask_jarvis_pending));
          const corr = String((latest && latest._correlation_id) || window.__askArgusActiveCorrelation || '');
          if (typeof window.__biggyNowcoastMapDeliveryBlocksPttHydration === 'function'
              && window.__biggyNowcoastMapDeliveryBlocksPttHydration(corr)) {
            return false;
          }
        }
        return true;
      } catch (error) {
        try { console.warn('[biggy] PTT session hydration will retry', error); } catch (_) {}
        return false;
      }
    }

    async function refreshPttProgress(status) {
      const phase = String(status.phase || '').toLowerCase();
      if (phase !== 'processing' && phase !== 'speaking') return false;
      const sid = String(
        pttLinkedSessionIdFromStatus(status) || currentHermesSessionId() || ''
      ).trim();
      if (!isValidSessionId(sid)) return false;
      if (phase === 'processing') {
        beginTravelRequest(status.turn_transcript, status.turn_request_id || status.turn_transcript);
        pollBiggySyncProgress(sid, null, status);
      }
      const now = Date.now();
      if (progressHydrationPromise || (now - lastProgressHydrationAt) < 1200) return false;
      lastProgressHydrationAt = now;
      progressHydrationPromise = hydratePttSessionMessages(
        sid,
        `ptt-${phase}-progress`,
        { includeVisuals: false },
      );
      try {
        return await progressHydrationPromise;
      } finally {
        progressHydrationPromise = null;
      }
    }

    async function refreshCompletedPttTurn(status, reason) {
      const completionSid = String(status.completion_session_id || '');
      if (!acceptPttCompletion(status)) return false;
      try {
        const hydrated = await hydratePttSessionMessages(
          completionSid,
          reason,
          {
            includeVisuals: true,
            floorTs: liveTurn.bound()
              ? 0
              : Math.max(0, Number(status.completion_timestamp || 0) - 120),
          },
        );
        if (!hydrated) return false;
        await syncActiveSession();
        return true;
      } catch (error) {
        try { console.warn('[biggy] PTT completion refresh will retry', error); } catch (_) {}
        return false;
      }
    }

    async function pollPttStatus() {
      // A status tick can trigger session hydration while a turn is active.
      // Never queue a second complete poll behind a slow tablet/network hop:
      // stale concurrent polls were able to multiply work for the one active
      // turn and starve the renderer after the first ask.
      if (document.hidden || pttPollInFlight) return;
      pttPollInFlight = true;
      try {
        const status = await proxyJson('/ptt/status');
        applyPttStatus(status);
        bindLiveTurnFromStatus(status);
        await syncActiveSession(
          pttLinkedSessionIdFromStatus(status) || status.completion_session_id,
        );
        await refreshPttProgress(status);
        const completionTs = Number(status.completion_timestamp || 0);
        if (!completionBaselineEstablished) {
          completionBaselineEstablished = true;
          const recentCompletion = completionTs > 0 && ((Date.now() / 1000) - completionTs) <= 90;
          if (recentCompletion && acceptPttCompletion(status)) {
            const refreshed = await refreshCompletedPttTurn(status, 'ptt-baseline-refresh');
            if (!refreshed) return;
          }
          lastCompletionTimestamp = completionTs;
          return;
        }
        if (completionTs > lastCompletionTimestamp) {
          if (!acceptPttCompletion(status)) return;
          const refreshed = await refreshCompletedPttTurn(status, 'ptt-completion');
          // Do not consume the event until the visible session and cards have
          // hydrated. A transient load failure must retry on the next poll.
          if (refreshed) lastCompletionTimestamp = completionTs;
        }
      } catch (_) {
        pttDeviceAlive = false; pttAudioRouteReady = false;
        paintPttReadiness();
        routeBtn.classList.remove('ok', 'active');
        routeBtn.classList.add('down');
        recordRailEvidence(ptt, false, 'Existing pedal-status request failed.');
        recordRailEvidence(routeBtn, false, 'Existing audio-route status request failed.');
      } finally {
        pttPollInFlight = false;
      }
    }

    pollPttStatus();
    pollArgusSpeechMeter();
    setInterval(() => { pollPttStatus().catch(() => {}); }, 1500);
    // Selection presence is independent of display polling. Background browser
    // timers can still be suspended; only the server's verified selection receipt
    // may bridge that gap, never a status/completion SID fallback.
    setInterval(() => { syncActiveSession().catch(() => {}); }, SESSION_REPOST_INTERVAL_MS);
    // Speech envelopes are rendered locally at animation-frame cadence once
    // discovered. Polling the sidecar every 80 ms created a continuous HTTP
    // storm alongside the 3D galaxy and could starve Chrome's main renderer.
    // A 400 ms discovery cadence preserves a responsive speaking indicator
    // while keeping status traffic bounded.
    setInterval(() => { pollArgusSpeechMeter().catch(() => {}); }, 400);
  }

  async function refreshIdentity() {
    try {
      const profiles = await jsonGet('/api/profiles');
      if (profiles && profiles.active) state.profile = String(profiles.active).trim() || 'biggy';
      const active = Array.isArray(profiles && profiles.profiles)
        ? profiles.profiles.find((p) => p && p.is_active) || profiles.profiles[0]
        : null;
      if (active) {
        if (active.model) state.model = String(active.model);
        if (active.provider) {
          state.provider = String(active.provider);
          state.providerLabel = providerLabel(active.provider);
        }
      }
      if (profiles && profiles.single_profile_mode) state.ready = true;
    } catch (_) {}

    try {
      const onboard = await jsonGet('/api/onboarding/status');
      const system = onboard && onboard.system ? onboard.system : {};
      if (system.current_model) state.model = String(system.current_model);
      if (system.current_provider) {
        state.provider = String(system.current_provider);
        state.providerLabel = providerLabel(system.current_provider);
      }
      state.ready = true;
    } catch (_) {}

    try {
      const settings = await jsonGet('/api/settings');
      if (settings && settings.default_model_provider && !state.provider) {
        state.provider = String(settings.default_model_provider);
        state.providerLabel = providerLabel(settings.default_model_provider);
      }
      window._botName = BRAND;
    } catch (_) {
      window._botName = BRAND;
    }

    try {
      if (state.model) window._defaultModel = state.model;
      if (state.provider) window._activeProvider = state.provider;
      if (typeof S !== 'undefined' && S && state.profile === 'biggy') {
        S.activeProfile = 'biggy';
        S.activeProfileIsDefault = false;
      }
    } catch (_) {}

    syncModelFromDom();
    updateIdentityChip();
    forceChromeLabels();
    installArgusResponseLabels();
    installComposerBranding();
    installBiggyVoiceLabels();
    installBiggyV6VoiceController();
    installGuiDiagnostics();
    removeCaduceus();
  }

  // Biggy is the coordinator GUI — Owner-ACK dispose UI is disabled here.
  // Dispose stays on Smedley (or a dedicated Owner surface) when needed.
  const FEATURES = Object.freeze({
    approvalsEnabled: false,
    diagnosticsEnabledDefault: false,
    guiId: GUI_ID,
    profileId: PROFILE_ID,
    // Later A.R.G.U.S. voice path routes here. This slice does not replace Austin.
    argusVoice: Object.freeze({
      enabled: false,
      route: 'austin',
      note: 'Voice seam only — Austin remains the Biggy default.',
    }),
  });
  try {
    Object.defineProperty(window, '__BIGGY_FEATURES__', {
      value: FEATURES,
      writable: false,
      configurable: false,
    });
  } catch (_) {
    window.__BIGGY_FEATURES__ = FEATURES;
  }

  function purgeOwnerAckArtifacts() {
    // Fail closed: strip any leftover dispose panel from a prior Biggy build.
    document.querySelectorAll(
      '#biggyOwnerAckPanel, .biggy-owner-ack-panel, [data-testid="biggy-owner-ack"], [data-approval-widget]'
    ).forEach((node) => node.remove());
  }

  let argusOrbFlight = false;
  let argusHealthTimer = null;
  let argusOrbState = 'offline';

  // Maps bridge states onto V6's own is-listen/is-think/is-speak orb
  // classes (colour-only, no pulsing — same rule V6 itself follows) plus
  // two additions (is-offline/is-error) for states V6's own orb never has
  // to render.
  const REACTOR_ORB_CLASS = Object.freeze({
    offline: 'is-offline',
    online: '',
    thinking: 'is-think',
    speaking: 'is-speak',
    'tool-running': 'is-think',
    error: 'is-error',
    dispatch: 'is-think',
    working: 'is-think',
  });

  function setArgusOrbState(state, detail) {
    const next = ORB_STATES.includes(state) ? state : 'error';
    argusOrbState = next;
    const frame = document.getElementById('biggyV6World');
    if (frame && frame.contentWindow) {
      try {
        // The world animates only 'thinking'; any active work should read as busy there.
        const worldState = ['working', 'dispatch', 'tool-running'].includes(next) ? 'thinking' : next;
        frame.contentWindow.postMessage(
          { type: 'biggy-argus-state', state: worldState },
          window.location.origin,
        );
      } catch (_) {}
    }
    const orb = document.getElementById('j-orb');
    if (!orb) return;
    orb.className = REACTOR_ORB_CLASS[next] || '';
    orb.setAttribute('status', next === 'tool-running' ? 'TOOL RUNNING' : next);
    const label = detail ? `${next}: ${detail}` : next;
    orb.setAttribute('title', `A.R.G.U.S. ${label}`);
    orb.setAttribute('aria-label', `A.R.G.U.S. ${label}`);
  }

  // The orb mirrors what the GUI is doing. Speech and Ask-Argus flights own it
  // while active; a finished run holds its outcome briefly before health resumes.
  let biggyPttPhase = 'idle';
  let biggyOrbActive = '';
  let biggyOrbHeld = { state: '', until: 0 };
  let biggyOrbRun = { tools: false, failed: false };
  const BIGGY_ORB_DETAIL = Object.freeze({
    listening: 'listening',
    thinking: 'Biggy thinking',
    working: 'tool running',
    warning: 'a tool call failed',
    dispatch: 'handing off to A.R.G.U.S.',
    success: 'done',
    error: 'request failed',
  });

  function biggyOrbMessages() {
    return (typeof S !== 'undefined' && S && Array.isArray(S.messages)) ? S.messages : [];
  }

  function biggyOrbActivity(sid) {
    if (biggyPttPhase === 'listening') return 'listening';
    const run = sid ? (biggyStreamRun(sid) || biggySyncRun(sid)) : null;
    if (run) {
      const tools = run.tools.filter((tc) => tc && tc.name);
      if (tools.length) biggyOrbRun.tools = true;
      if (tools.some((tc) => tc.done && tc.is_error)) biggyOrbRun.failed = true;
      const last = tools[tools.length - 1];
      if (last && !last.done) return 'working';
      return last && last.is_error ? 'warning' : 'thinking';
    }
    const tail = biggyOrbMessages().at(-1);
    if (tail && (tail.ask_argus_pending || tail.ask_jarvis_pending)) return 'dispatch';
    if (typeof S !== 'undefined' && S && S.busy && S.session && S.session.session_id === sid) return 'thinking';
    return biggyPttPhase === 'processing' ? 'thinking' : '';
  }

  function biggyOrbOutcome() {
    const reply = [...biggyOrbMessages()].reverse().find((message) => message && message.role === 'assistant');
    if (/^\s*\*\*Error:\*\*/.test(String(reply?.content || ''))) return 'error';
    if (biggyOrbRun.failed) return 'warning';
    return biggyOrbRun.tools ? 'success' : '';
  }

  function syncBiggyOrbActivity() {
    if (argusSpeechPulseSignature || biggyPttPhase === 'speaking' || argusOrbFlight) return;
    const next = biggyOrbActivity(currentHermesSessionId());
    if (next) {
      if (next !== biggyOrbActive || argusOrbState !== next) {
        biggyOrbActive = next;
        biggyOrbHeld = { state: '', until: 0 };
        setArgusOrbSpeaker(next === 'dispatch' ? 'argus-' : (next === 'listening' ? '' : 'biggy-'));
        setArgusOrbState(next, BIGGY_ORB_DETAIL[next]);
      }
      return;
    }
    if (biggyOrbActive) {
      biggyOrbActive = '';
      const outcome = biggyOrbOutcome();
      biggyOrbRun = { tools: false, failed: false };
      if (outcome) {
        biggyOrbHeld = { state: outcome, until: Date.now() + (outcome === 'success' ? 2500 : 8000) };
        setArgusOrbState(outcome, BIGGY_ORB_DETAIL[outcome]);
        return;
      }
    } else if (!biggyOrbHeld.state || Date.now() < biggyOrbHeld.until) {
      return;
    }
    biggyOrbHeld = { state: '', until: 0 };
    setArgusOrbSpeaker('');
    pollArgusHealth().catch(() => {});
  }

  let argusSpeechPulseFrame = null;
  let argusSpeechPulseSignature = '';
  let argusSpeechPulseEnvelope = [];
  let argusSpeechPulseStartedAt = 0;
  let argusSpeechPulseSampleMs = 40;
  let argusSpeechPulseGain = 1;
  let argusSpeechPulseLeadMs = 80;
  let argusSpeechGainPreviewTimer = null;

  async function loadArgusSpeechSyncSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem(ARGUS_SYNC_STORAGE_KEY) || '{}');
      const gain = Number(saved.gain);
      const leadMs = Number(saved.lead_ms);
      if (Number.isFinite(gain)) argusSpeechPulseGain = Math.max(.5, Math.min(2, gain));
      if (Number.isFinite(leadMs)) argusSpeechPulseLeadMs = Math.max(-250, Math.min(300, leadMs));
    } catch (_) {}
    try {
      const saved = await operatorFetch('/api/biggy/operator-settings');
      const gain = Number(saved.speech_sync_gain);
      const leadMs = Number(saved.speech_sync_lead_ms);
      if (Number.isFinite(gain)) argusSpeechPulseGain = Math.max(.5, Math.min(2, gain));
      if (Number.isFinite(leadMs)) argusSpeechPulseLeadMs = Math.max(-250, Math.min(300, leadMs));
      try {
        localStorage.setItem(ARGUS_SYNC_STORAGE_KEY, JSON.stringify({
          gain: argusSpeechPulseGain,
          lead_ms: argusSpeechPulseLeadMs,
        }));
      } catch (_) {}
    } catch (_) {}
  }

  function saveArgusSpeechSyncSettings() {
    try {
      localStorage.setItem(ARGUS_SYNC_STORAGE_KEY, JSON.stringify({
        gain: argusSpeechPulseGain,
        lead_ms: argusSpeechPulseLeadMs,
      }));
    } catch (_) {}
    operatorFetch('/api/biggy/operator-settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        speech_sync_gain: argusSpeechPulseGain,
        speech_sync_lead_ms: argusSpeechPulseLeadMs,
      }),
    }).catch(() => {});
  }

  function stopArgusSpeechPulse() {
    if (argusSpeechPulseFrame) cancelAnimationFrame(argusSpeechPulseFrame);
    argusSpeechPulseFrame = null;
    argusSpeechPulseSignature = '';
    argusSpeechPulseEnvelope = [];
    argusSpeechPulseStartedAt = 0;
    argusSpeechPulseSampleMs = 40;
    const orb = document.getElementById('j-orb');
    if (orb) {
      orb.style.setProperty('--beat', '0');
      orb.style.setProperty('--orb-scale', '1');
    }
    if (orb) orb.setAttribute('beat', '0');
    setArgusOrbSpeaker('');
  }

  // speak_on_smedley.py prefixes the playback generation with the speaking voice.
  function setArgusOrbSpeaker(generation) {
    const orb = document.getElementById('j-orb');
    if (!orb) return;
    const label = String(generation || '').startsWith('biggy-') ? 'BIGGY' : 'A.R.G.U.S.';
    if (orb.getAttribute('label') !== label) orb.setAttribute('label', label);
  }

  function renderArgusSpeechFrame() {
    const orb = document.getElementById('j-orb');
    if (!orb || !argusSpeechPulseSignature) return;
    const elapsed = Date.now() - argusSpeechPulseStartedAt + argusSpeechPulseLeadMs;
    const index = Math.floor(Math.max(0, elapsed) / argusSpeechPulseSampleMs);
    if (index >= argusSpeechPulseEnvelope.length) {
      stopArgusSpeechPulse();
      if (!argusOrbFlight) pollArgusHealth().catch(() => {});
      return;
    }
    const measured = Number(argusSpeechPulseEnvelope[index] || 0);
    const rawLevel = Math.max(0, Number.isFinite(measured) ? measured : 0);
    const level = Math.max(0, Math.min(2, rawLevel * argusSpeechPulseGain));
    // The measured RMS envelope drives the core and authored blue ring. Gain
    // is allowed to reach 2x so the tuner produces a plainly visible change.
    orb.style.setProperty('--beat', String(level * .82));
    orb.style.setProperty('--orb-scale', String(1 + (level * .028)));
    orb.setAttribute('beat', String(level));
    argusSpeechPulseFrame = requestAnimationFrame(renderArgusSpeechFrame);
  }

  function startArgusSpeechPulse(meter) {
    const generation = String((meter && meter.generation) || '').trim();
    const envelope = Array.isArray(meter && meter.envelope) ? meter.envelope : [];
    if (!generation || !envelope.length) return;
    if (argusSpeechPulseFrame && generation === argusSpeechPulseSignature) return;
    stopArgusSpeechPulse();
    argusSpeechPulseSignature = generation;
    argusSpeechPulseEnvelope = envelope.map((value) => Number(value) || 0);
    argusSpeechPulseStartedAt = Number(meter.started_at || 0) * 1000;
    argusSpeechPulseSampleMs = Math.max(20, Math.min(200, Number(meter.sample_ms || 40)));
    argusSpeechPulseFrame = requestAnimationFrame(renderArgusSpeechFrame);
  }

  function installArgusSpeechSyncTuner(dock) {
    if (!dock) return;
    const toggle = dock.querySelector('#argusSpeechSyncToggle');
    const panel = dock.querySelector('#argusSpeechSyncPanel');
    const gain = dock.querySelector('#argusSpeechSyncGain');
    const lead = dock.querySelector('#argusSpeechSyncLead');
    const gainOut = dock.querySelector('#argusSpeechSyncGainOut');
    const leadOut = dock.querySelector('#argusSpeechSyncLeadOut');
    if (!toggle || !panel || !gain || !lead || !gainOut || !leadOut) return;
    if (toggle.dataset.bound === '1') return;
    toggle.dataset.bound = '1';

    const render = () => {
      gain.value = String(argusSpeechPulseGain);
      lead.value = String(argusSpeechPulseLeadMs);
      gainOut.textContent = `${Math.round(argusSpeechPulseGain * 100)}%`;
      leadOut.textContent = `${argusSpeechPulseLeadMs >= 0 ? '+' : ''}${Math.round(argusSpeechPulseLeadMs)} ms`;
    };
    render();
    loadArgusSpeechSyncSettings().then(render).catch(() => {});
    toggle.addEventListener('click', () => {
      const open = panel.hidden;
      panel.hidden = !open;
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    gain.addEventListener('input', () => {
      argusSpeechPulseGain = Math.max(.5, Math.min(2, Number(gain.value) || 1));
      saveArgusSpeechSyncSettings();
      render();
      if (!argusSpeechPulseSignature) {
        const visual = document.getElementById('j-orb');
        if (visual) {
          visual.setAttribute('beat', String(argusSpeechPulseGain));
          if (argusSpeechGainPreviewTimer) clearTimeout(argusSpeechGainPreviewTimer);
          argusSpeechGainPreviewTimer = setTimeout(() => {
            if (!argusSpeechPulseSignature) {
              visual.setAttribute('beat', '0');
            }
            argusSpeechGainPreviewTimer = null;
          }, 320);
        }
      }
    });
    lead.addEventListener('input', () => {
      argusSpeechPulseLeadMs = Math.max(-250, Math.min(300, Number(lead.value) || 0));
      saveArgusSpeechSyncSettings();
      render();
    });
  }

  function formatReactorModel(model) {
    const raw = String(model || '').trim();
    if (!raw) return '';
    return raw.split('/').pop() || raw;
  }

  let reactorModelEvidence = { model: '', provider: '', observedAt: '' };
  function updateModelEvidenceNote() {
    const note = document.getElementById('biggyModelEvidence');
    if (!note) return;
    const e = reactorModelEvidence;
    const text = e.loaded ? (e.model ? `Smedley loaded LLMs: ${e.model} · Checked: ${e.observedAt}.` : (e.available ? 'Smedley: no language models loaded.' : 'Smedley loaded-model state unavailable.')) : e.model
      ? `Last service report: ${e.model} · Provider: ${e.provider || 'not reported'} · Report received: ${e.observedAt}. Loaded/used: unverified.`
      : 'Service model/provider report unavailable. Loaded/used: unverified.';
    if (note.textContent !== text) note.textContent = text;
  }
  function setReactorModelChip(model, provider) {
    const orb = document.getElementById('j-orb');
    const reported = typeof model === 'string' ? model.trim() : '';
    const reportedProvider = typeof provider === 'string' ? provider.trim() : '';
    const short = formatReactorModel(reported);
    reactorModelEvidence = { model: reported, provider: reported ? reportedProvider : '', observedAt: reported ? new Date().toISOString() : '' };
    if (orb) {
      orb.setAttribute('model', short || '—');
      orb.title = reported
        ? `Service-reported model: ${reported}. Provider: ${reportedProvider || 'not reported'}. Model loading and actual use are unverified.`
        : 'Service model report unavailable. Model loading and actual use are unverified.';
    }
    updateModelEvidenceNote();
  }

  function buildReactorHud() {
    const NS = 'http://www.w3.org/2000/svg';
    const C = 100;
    const ticks = document.getElementById('hud-ticks');
    const dots = document.getElementById('hud-dots');
    const spokes = document.getElementById('hud-spokes');
    if (!ticks || ticks.childNodes.length) return;
    const line = (g, a, r1, r2) => {
      const rad = (a * Math.PI) / 180;
      const l = document.createElementNS(NS, 'line');
      l.setAttribute('x1', (C + r1 * Math.cos(rad)).toFixed(2));
      l.setAttribute('y1', (C + r1 * Math.sin(rad)).toFixed(2));
      l.setAttribute('x2', (C + r2 * Math.cos(rad)).toFixed(2));
      l.setAttribute('y2', (C + r2 * Math.sin(rad)).toFixed(2));
      g.appendChild(l);
    };
    for (let i = 0; i < 72; i += 1) line(ticks, i * 5, i % 6 === 0 ? 84 : 89, 96);
    for (let i = 0; i < 12; i += 1) line(spokes, i * 30, 13, 22);
    for (let i = 0; i < 5; i += 1) {
      const rad = ((-66 + i * 20) * Math.PI) / 180;
      const d = document.createElementNS(NS, 'circle');
      d.setAttribute('cx', (C + 74 * Math.cos(rad)).toFixed(2));
      d.setAttribute('cy', (C + 74 * Math.sin(rad)).toFixed(2));
      d.setAttribute('r', '1.7');
      d.setAttribute('class', 'dot');
      dots.appendChild(d);
    }
  }

  function collectBiggyContext() {
    const ctx = {
      project_id: '',
      display_name: '',
      workspace_name: '',
      synopsis: '',
    };
    try {
      const pid = (typeof _activeProject !== 'undefined') ? _activeProject : '';
      const none = (typeof NO_PROJECT_FILTER !== 'undefined') ? NO_PROJECT_FILTER : '__none__';
      if (pid && pid !== none) {
        ctx.project_id = String(pid);
        const projects = (typeof _allProjects !== 'undefined' && Array.isArray(_allProjects))
          ? _allProjects : [];
        const hit = projects.find((p) => p && p.project_id === pid);
        if (hit && hit.name) ctx.display_name = String(hit.name);
      }
    } catch (_) {}
    try {
      const wsNode = document.getElementById('workspaceName')
        || document.getElementById('titlebarWorkspace')
        || document.querySelector('.workspace-name, .ws-name');
      if (wsNode && wsNode.textContent) ctx.workspace_name = String(wsNode.textContent).trim();
      if (!ctx.workspace_name && typeof S !== 'undefined' && S && S.session) {
        ctx.workspace_name = String(S.session.cwd || S.session.workspace || '').trim();
      }
      if (!ctx.workspace_name) ctx.workspace_name = 'biggy';
    } catch (_) {}
    try {
      const syn = document.querySelector('[data-testid="project-synopsis"], .project-synopsis, #projectSynopsis');
      if (syn && syn.textContent) ctx.synopsis = String(syn.textContent).trim().slice(0, 500);
    } catch (_) {}
    return ctx;
  }

  async function jsonPost(path, body) {
    const options = {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    };
    if (typeof window.api === 'function') return window.api(path, options);
    const response = await fetch(path, { ...options, cache: 'no-store' });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${(await response.text()).slice(0, 300)}`);
    }
    return response.json();
  }

  function appendArgusTurn(question, answer, ok, errorText) {
    const userLine = String(question || '').trim();
    const reply = ok
      ? String(answer || '').trim()
      : (`**A.R.G.U.S. unavailable:** ${String(errorText || 'request failed')}`);
    try {
      if (typeof S !== 'undefined' && S && Array.isArray(S.messages)) {
        S.messages.push({ role: 'user', content: userLine, argus_runtime: true });
        S.messages.push({
          role: 'assistant',
          content: reply,
          assistant_identity: 'argus',
          argus_response: true,
          argus_runtime: true,
        });
        if (typeof renderMessages === 'function') renderMessages();
        labelArgusResponses(document);
        return;
      }
    } catch (_) {}
    const note = document.getElementById('biggyHeaderNote');
    if (note) note.textContent = reply.slice(0, 180);
  }

  let argusHealthInFlight = false;
  async function pollArgusHealth() {
    if (document.hidden || argusHealthInFlight || argusOrbFlight || argusSpeechPulseSignature) return;
    if (biggyOrbActive || biggyOrbHeld.state) return;
    argusHealthInFlight = true;
    try {
      const data = await jsonGet(V6_HEALTH_PATH);
      if (argusOrbFlight || argusSpeechPulseSignature || biggyOrbActive || biggyOrbHeld.state) return;
      const state = String((data && data.state) || (data && data.online ? 'online' : 'offline'));
      const detail = data && (data.model || data.error) ? String(data.model || data.error) : '';
      setArgusOrbState(ORB_STATES.includes(state) ? state : 'error', detail);
      const local = data && data.local_model_state;
      const localAvailable = !!(local && local.host === 'Smedley' && local.available && Array.isArray(local.loaded_models) && Math.abs(Date.now() - Number(local.observed_at_ms)) < 10000);
      const loaded = localAvailable ? local.loaded_models : [];
      const labels = loaded.map(model => /35b-a3b/i.test(model) ? 'A3B' : /gpt-oss-120b/i.test(model) ? '120B' : formatReactorModel(model));
      setReactorModelChip(localAvailable ? (labels.length ? labels.join(' + ') : 'None') : 'Unavailable', 'Smedley');
      const orb = document.getElementById('j-orb');
      if (orb) orb.title = localAvailable
        ? (loaded.length ? 'Smedley loaded LLMs: ' + loaded.join(', ') : 'Smedley: no language models loaded')
        : 'Smedley loaded-model state unavailable';
      reactorModelEvidence = {model:loaded.join(', '),provider:'LM Studio',observedAt:local && local.observed_at_ms ? new Date(local.observed_at_ms).toISOString() : '',loaded:true,available:localAvailable};
      updateModelEvidenceNote();
    } catch (err) {
      if (argusOrbFlight || argusSpeechPulseSignature) return;
      setArgusOrbState('error', String(err && err.message || err));
      setReactorModelChip('Unavailable', 'Smedley');
      const orb = document.getElementById('j-orb');
      if (orb) orb.title = 'Smedley loaded-model state unavailable';
      reactorModelEvidence = {model:'',provider:'Smedley',observedAt:'',loaded:true,available:false};
      updateModelEvidenceNote();
    } finally {
      argusHealthInFlight = false;
    }
  }

  const argusModuleContext = Object.freeze({module:'argus', scope_id:'ask_argus', source:'ask_argus', provenance:'owner_gui'});
  async function askArgus(raw) {
    const question = String(raw || '').trim();
    const note = document.getElementById('biggyHeaderNote');
    if (!question) { if (note) note.textContent = 'Type a question, then Ask Argus.'; return; }
    if (question.length > 2000) { if (note) note.textContent = 'Enter a question of up to 2000 characters.'; return; }
    if (argusOrbFlight) return;
    if (typeof window.biggyWorkspaceDiscuss !== 'function') {
      if (note) note.textContent = 'The Biggy conversation bridge is unavailable. Your draft is retained.'; return;
    }
    argusOrbFlight = true;
    setArgusOrbState('thinking', 'request in flight');
    if (note) note.textContent = 'A.R.G.U.S. thinking…';
    try {
      const snapshot = {task_id:'workspace_general',revision:0,title:'General Argus discussion',notes:'',provenance:'owner',module_context:argusModuleContext};
      const result = await window.biggyWorkspaceDiscuss(question, snapshot, crypto.randomUUID());
      if (result.current_scope === false) return result;
      if (result.pending === true) {
        setArgusOrbState('thinking', 'read unresolved');
        if (note) note.textContent = result.progress || 'This request is unresolved; nothing was resent.';
      } else if (result.read_terminal === true) {
        setArgusOrbState('error', result.message);
        if (note) note.textContent = result.message || 'No verified answer is available.';
      } else {
        setArgusOrbState('online', 'reply received');
        if (note) note.textContent = '';
      }
      return result;
    } catch (err) {
      setArgusOrbState('error', String(err && err.message || err));
      if (note) note.textContent = String(err && err.message || err);
    } finally { argusOrbFlight = false; }
  }

  function installArgusBridge(header) {
    if (!header || header.dataset.argusBound === '1') return;
    header.dataset.argusBound = '1';
    const prompt = header.querySelector('#biggyAskArgusPrompt');
    const btn = header.querySelector('#biggyAskArgus');
    let inputVersion = 0;
    prompt?.addEventListener('input', () => { inputVersion += 1; });
    const submit = async () => {
      const version = inputVersion;
      const typed = prompt && prompt.value ? String(prompt.value) : '';
      const composer = document.getElementById('msg');
      const fallback = composer && !composer.isContentEditable
        ? String(composer.value || '')
        : String((composer && composer.textContent) || '');
      const question = typed.trim() || fallback.trim();
      const result = await askArgus(question);
      if (prompt && typed.trim() && result?.submission_accepted === true && result.current_scope !== false
          && prompt.value === typed && inputVersion === version) {
        prompt.value = ''; prompt.dispatchEvent(new Event('input', {bubbles:true}));
      }
    };
    if (btn) {
      btn.addEventListener('click', (ev) => {
        ev.preventDefault();
        submit();
      });
    }
    if (prompt) {
      prompt.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' && !ev.shiftKey) {
          ev.preventDefault();
          ev.stopPropagation();
          submit();
        }
      });
    }
    pollArgusHealth();
    if (argusHealthTimer) clearInterval(argusHealthTimer);
    argusHealthTimer = setInterval(() => { pollArgusHealth().catch(() => {}); }, 5000);
  }

  // A.R.G.U.S. 3D graph/galaxy — replaces the static Iwo background image.
  // Loaded from Biggy's own same-origin, fixed, read-only proxy route
  // (never a direct browser request to the standalone V6 service port);
  // see api/argus_world.py. Falls back to a clean placeholder if WebGL
  // is unsupported or the embedded scene fails to initialize (e.g. no
  // network access to the Three.js CDN the V6 viewer's importmap points at).
  function hasWebGLSupport() {
    try {
      const canvas = document.createElement('canvas');
      return !!(window.WebGLRenderingContext
        && (canvas.getContext('webgl') || canvas.getContext('experimental-webgl')));
    } catch (_) {
      return false;
    }
  }

  function showV6WorldFallback(fallback, reasonText) {
    if (!fallback) return;
    const reason = fallback.querySelector('#biggyV6WorldFallbackReason');
    if (reason) reason.textContent = reasonText;
    fallback.classList.add('is-active');
  }

  function postRagTrace(trace) {
    const frame = document.getElementById('biggyV6World');
    if (!ragWorldReady) {
      pendingRagTrace = trace;
      return;
    }
    try {
      if (frame && frame.contentWindow) {
        frame.contentWindow.postMessage({ type: 'biggy-rag-trace', trace }, window.location.origin);
      }
    } catch (_) {}
  }

  function clearRagTrace() {
    pendingRagTrace = null;
    const frame = document.getElementById('biggyV6World');
    // The receipt is display state, not durable session state.  Remove it
    // immediately so Home cannot leave stale evidence attached to the frame
    // while the iframe processes the clear request.
    if (frame) frame.removeAttribute('data-rag-trace');
    if (!ragWorldReady || !frame || !frame.contentWindow) return;
    try {
      frame.contentWindow.postMessage({ type: 'biggy-rag-trace-clear' }, window.location.origin);
    } catch (_) {}
  }

  function traceFromRagPayload(payload) {
    if (!payload || typeof payload !== 'object') return;
    const receipt = payload.retrieval_receipt && typeof payload.retrieval_receipt === 'object'
      ? payload.retrieval_receipt : null;
    const active = payload.active_document && typeof payload.active_document === 'object'
      ? payload.active_document : null;
    const source = String((receipt && receipt.source) || (active && active.source) || '').trim();
    const pdfPage = Number((receipt && (receipt.pdf_page || receipt.page_hint))
      || (active && active.page_hint) || 0);
    const printedPage = Number((receipt && receipt.printed_page) || 0);
    // A green route is earned only by a concrete retrieval receipt.  A red
    // segment needs a concrete file path as well; we never invent one for a
    // no-match answer because that would falsely accuse a document branch.
    if (receipt && source) {
      postRagTrace({
        state: payload.error ? 'failed' : 'complete',
        source,
        pdfPage: Number.isFinite(pdfPage) && pdfPage > 0 ? pdfPage : null,
        printedPage: Number.isFinite(printedPage) && printedPage > 0 ? printedPage : null,
      });
    } else if (payload.document_route && payload.error && source) {
      postRagTrace({
        state: 'failed', source,
        pdfPage: Number.isFinite(pdfPage) && pdfPage > 0 ? pdfPage : null,
        printedPage: Number.isFinite(printedPage) && printedPage > 0 ? printedPage : null,
      });
    }
  }

  function isGalaxyTraceEligibleMessage(message) {
    if (!message || message.role !== 'assistant'
        || message.ask_argus_pending || message.ask_jarvis_pending) return false;
    const identity = String(message.assistant_identity || '').toLowerCase();
    const isArgus = !!(message.core_result_receipt && (message.map_view_model || message.trip_plan_view_model))
      || identity === 'argus' || identity === 'jarvis' || message.capability_owners?.rag === 'argus'
      || message.ask_argus_hard_bind || message.argus_response || message.argus_v1
      || message.ask_jarvis_hard_bind || message.jarvis_response || message.jarvis_v6;
    if (!isArgus) return false;
    // Travel and other action cards can legitimately carry agent evidence for
    // their own response.  They are not corpus-navigation results, so they
    // must never refocus or recolor the RAG galaxy.
    return ![
      message.map_view_model,
      message.recommendation_view_model,
      message.trip_plan_view_model,
      message.lodging_view_model,
      message.visual_action_view_model,
    ].some((model) => model && typeof model === 'object');
  }

  function galaxyTraceCitation(message) {
    const evidence = message && message.rag_evidence && typeof message.rag_evidence === 'object'
      ? message.rag_evidence : null;
    const citations = evidence && Array.isArray(evidence.citations) ? evidence.citations : [];
    const citation = citations.find((item) => item && typeof item === 'object' && item.source);
    if (citation) return citation;
    // Deterministic document routing stores its concrete retrieval receipt
    // separately from general PA evidence.  It is equally traceable and, most
    // importantly, belongs to this exact session correlation.
    const receipt = message && message.retrieval_receipt;
    if (receipt && typeof receipt === 'object' && receipt.source) return receipt;
    const active = message && message.active_document;
    return active && typeof active === 'object' && active.source ? active : null;
  }

  function installRagTraceObserver() {
    if (ragTraceObserverInstalled || typeof window.fetch !== 'function') return;
    ragTraceObserverInstalled = true;
    const nativeFetch = window.fetch.bind(window);
    // Biggy's native `/api/chat/start` endpoint owns its streaming/session
    // lifecycle.  Do not clone, parse, or otherwise observe it here: doing so
    // puts visual tracing on the synchronous path of the primary composer.
    // The V6 bridge response is a small JSON contract, which is the only
    // response this observer is allowed to inspect.
    const isTraceableRequest = (request) => request.includes(V6_CHAT_PATH);
    window.fetch = async (...args) => {
      const request = String(args[0] && (args[0].url || args[0]) || '');
      const traceable = isTraceableRequest(request);
      if (traceable) clearRagTrace();
      const response = await nativeFetch(...args);
      try {
        if (traceable) {
          response.clone().json().then(traceFromRagPayload).catch(() => {});
        }
      } catch (_) {}
      return response;
    };
    if (!ragTraceStatusListenerInstalled) {
      ragTraceStatusListenerInstalled = true;
      window.addEventListener('message', (event) => {
        if (event.origin !== window.location.origin) return;
        const data = event.data || {};
        const frame = document.getElementById('biggyV6World');
        if (data.type === 'biggy-rag-world-ready') {
          ragWorldReady = true;
          if (frame && frame.contentWindow) {
            try {
              const visible = frame.dataset.ragVisible === '1';
              frame.contentWindow.postMessage(
                { type: 'biggy-rag-visibility', visible },
                window.location.origin,
              );
              if (visible && frame.dataset.ragHomePending === '1') {
                frame.contentWindow.postMessage({ type: 'biggy-rag-home' }, window.location.origin);
              }
            } catch (_) {}
          }
          if (pendingRagTrace && frame && frame.contentWindow) {
            const trace = pendingRagTrace;
            pendingRagTrace = null;
            frame.contentWindow.postMessage(
              { type: 'biggy-rag-trace', trace },
              window.location.origin,
            );
          }
          return;
        }
        if (data.type === 'biggy-rag-home-applied' && frame) {
          // The fresh iframe stays invisible over the boot starfield until
          // its camera is at the exact same HOME baseline as the cockpit.
          frame.removeAttribute('data-rag-stage');
          delete frame.dataset.ragHomePending;
          return;
        }
        if (data.type === 'biggy-rag-trace-applied' && frame) {
          frame.dataset.ragTrace = JSON.stringify(data.trace || {});
        }
        if (data.type === 'biggy-rag-trace-cleared' && frame) {
          frame.removeAttribute('data-rag-trace');
        }
        if (data.type === 'biggy-galaxy-filter-focused') {
          markGalaxyFilterSelection(String(data.path || ''), Number(data.nodes || 0));
        }
        if (data.type === 'biggy-galaxy-filter-restored') {
          markGalaxyFilterSelection('', 0);
        }
      });
    }
  }

  function ensureArgusRagOverview(mainChat) {
    const host = mainChat || document.getElementById('mainChat');
    if (!host) return null;
    let hud = host.querySelector('#biggyArgusRagOverview');
    if (!hud) {
      hud = el('section', 'biggy-argus-rag-overview');
      hud.id = 'biggyArgusRagOverview';
      hud.dataset.biggyLayer = 'workspace';
      hud.setAttribute('data-testid', 'biggy-argus-rag-overview');
      hud.setAttribute('aria-label', 'ARGUS RAG overview');
      host.appendChild(hud);
    }
    if (!hud.querySelector('#biggyArgusRagSummary')) {
      hud.innerHTML = '<div id="biggyArgusRagSummary" class="biggy-argus-rag-summary">'
        + '<div class="biggy-argus-rag-title">A.R.G.U.S.</div>'
        + '<div class="biggy-argus-rag-subtitle">AUGMENTED RETRIEVAL &amp; GROUNDED UNDERSTANDING SYSTEM</div>'
        + '<div class="biggy-argus-rag-section">SYSTEM STATUS</div>'
        + '<div class="biggy-argus-rag-state is-offline">● AWAITING INGEST STATUS</div></div>';
    }
    ensureArgusRagIngestTools(hud);
    if (!hud.querySelector('#biggyArgusRagClose')) {
      const close = el('button', 'biggy-argus-rag-close');
      close.type = 'button';
      close.id = 'biggyArgusRagClose';
      close.textContent = 'Close';
      close.setAttribute('aria-label', 'Close RAG panel');
      close.addEventListener('click', (event) => { event.preventDefault(); setArgusRagPanelVisible(false, null, true); });
      hud.prepend(close);
    }
    return hud;
  }

  function loadArgusRagPanelVisible() {
    try {
      const stored = localStorage.getItem(ARGUS_RAG_PANEL_STORAGE_KEY);
      return stored === null ? true : stored !== '0';
    } catch (_) {
      return true;
    }
  }

  function setArgusRagPanelVisible(visible, button, persist) {
    const host = document.getElementById('mainChat');
    const overview = ensureArgusRagOverview(host);
    const control = button || document.getElementById('biggyCockpitRag');
    const next = visible !== false;
    // The shared dock may now belong to another utility; close only RAG's filter.
    if (!next) {
      const filterDock = document.getElementById('biggyTravelMapDialog');
      if (filterDock?.dataset.activeCategory === 'filter') filterDock.__biggySetCollapsed?.(true);
    }
    if (next && persist) {
      dismissedTravelCorrelation = String(window.__askArgusActiveCorrelation || '');
      invalidateTravelVisuals();
      const lane = document.getElementById('biggyArgusConversationLane');
      if (lane) {
        lane.dataset.homeHidden = '1';
        lane.hidden = true;
        syncNativeTranscriptPresentation(lane);
      }
    }
    // The graph is intentionally not part of the boot path.  Constructing the
    // iframe starts the WebGL module and lays out the full corpus, which was
    // both a visible one-frame Galaxy flash and needless startup work when RAG
    // was closed.  Launch it only on an explicit RAG reveal.
    if (next && host && !document.getElementById('biggyV6World')) {
      installBiggyV6World(host);
    }
    if (overview) overview.hidden = !next;
    if (host) host.classList.toggle('biggy-rag-panel-off', !next);
    if (control) {
      // Selection alone drives green border/text. Availability stays on the dot.
      control.classList.remove('ok', 'down', 'muted', 'active');
      control.setAttribute('aria-pressed', next ? 'true' : 'false');
      control.title = next ? 'Hide the A.R.G.U.S. RAG panel' : 'Show the A.R.G.U.S. RAG panel';
      control.setAttribute('aria-label', control.title);
    }
    if (persist) {
      try { localStorage.setItem(ARGUS_RAG_PANEL_STORAGE_KEY, next ? '1' : '0'); } catch (_) {}
    }
    if (next) startArgusRagIngestPolling();
    else stopArgusRagIngestPolling();
    const frame = document.getElementById('biggyV6World');
    if (frame) {
      const wasVisible = frame.dataset.ragVisible === '1';
      frame.dataset.ragVisible = next ? '1' : '0';
      if (next && !wasVisible) frame.dataset.ragHomePending = '1';
      try {
        if (frame.contentWindow && ragWorldReady) frame.contentWindow.postMessage(
          { type: 'biggy-rag-visibility', visible: next },
          window.location.origin,
        );
        // A deliberate RAG reveal always begins from the complete HOME view.
        // Filters and evidence traces may move the camera after this baseline.
        if (next && !wasVisible && ragWorldReady) frame.contentWindow.postMessage(
          { type: 'biggy-rag-home' },
          window.location.origin,
        );
      } catch (_) {}
    }
    requestAnimationFrame(() => syncArgusConversationLaneBoundary());
  }

  function syncNativeTranscriptPresentation(lane, host) {
    // Biggy IWO cockpit owns chat *presentation* for its whole lifetime:
    // suppress the native central transcript whether the left LIVE lane is
    // visible, HOME-hidden, empty, or still initializing. History/DOM stay.
    // Non-Biggy Hermes/Smedley (no IWO class) are unaffected.
    host = host || document.getElementById('mainChat');
    if (!host) return;
    const cockpitOwns = host.classList.contains(IWO_CLASS);
    host.classList.toggle('biggy-conversation-lane-owns', cockpitOwns);
    const shell = host.querySelector('.messages-shell');
    if (shell) {
      if (cockpitOwns) shell.setAttribute('aria-hidden', 'true');
      else shell.removeAttribute('aria-hidden');
    }
  }

  // Load the small optional diagnostic without changing conversation state.
  const reflexScript = document.createElement('script');
  reflexScript.src = '/static/core-reflex.js?v=18040382fa375a24';
  document.head.appendChild(reflexScript);
  const monitorScript = document.createElement('script');
  monitorScript.src = `/static/core-monitor.js?v=${encodeURIComponent(BUILD_ID)}-monitor-voice-sol08-922c29f6223eea2b`;
  document.head.appendChild(monitorScript);

  function ensureArgusConversationLane(mainChat) {
    const host = mainChat || document.getElementById('mainChat');
    if (!host) return null;
    let lane = host.querySelector('#biggyArgusConversationLane');
    if (lane) return lane;
    lane = el('section', 'biggy-argus-conversation-lane');
    lane.id = 'biggyArgusConversationLane';
    lane.dataset.biggyLayer = 'conversation';
    lane.setAttribute('data-testid', 'biggy-argus-conversation-lane');
    lane.setAttribute('aria-label', 'Biggy and ARGUS conversation');
    lane.hidden = true;
    lane.innerHTML = '<div class="biggy-argus-conversation-heading">CONVERSATION // LIVE</div>'
      + '<div class="biggy-argus-conversation-turns" aria-live="polite"></div>';
    host.appendChild(lane);
    syncArgusConversationLaneBoundary(lane, host);
    return lane;
  }

  function syncArgusConversationLaneBoundary(lane, host) {
    lane = lane || document.getElementById('biggyArgusConversationLane');
    host = host || document.getElementById('mainChat');
    // Always clear the full-width bottom overlay band (#composerWrap). The
    // half-width centered #composerBox often does not horizontally intersect
    // the left conversation lane, so gating on that box let cards paint under
    // the opaque composer/fleet overlay.
    const overlay = document.getElementById('composerWrap');
    if (!lane || !host || !overlay) return;
    const hostRect = host.getBoundingClientRect();
    const overlayRect = overlay.getBoundingClientRect();
    const overlapBoundary = Math.max(132, Math.round(hostRect.bottom - overlayRect.top + 18));
    lane.style.setProperty('--biggy-conversation-bottom', overlapBoundary + 'px');
    // This is the conversation's sole geometry owner. Clamp actual viewport
    // bounds, accounting for an ancestor's scroll/transform; diagnostics never
    // reposition the lane. Valid existing inline positions are left intact.
    if (!lane.hidden) {
      const rect = lane.getBoundingClientRect();
      const width = window.innerWidth, height = window.innerHeight;
      if (rect.width > 0 && rect.height > 0 && width > 0 && height > 0) {
        const x = Math.max(8, Math.min(rect.left, width - rect.width - 8));
        const y = Math.max(8, Math.min(rect.top, height - rect.height - 8));
        const style = getComputedStyle(lane);
        const extra = axis => style.boxSizing === 'border-box' ? 0 : axis.reduce((sum, key) => sum + (parseFloat(style[key]) || 0), 0);
        const cssWidth = parseFloat(style.width) + extra(['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth']);
        const cssHeight = parseFloat(style.height) + extra(['paddingTop', 'paddingBottom', 'borderTopWidth', 'borderBottomWidth']);
        const scaleX = cssWidth > 0 ? rect.width / cssWidth : 1;
        const scaleY = cssHeight > 0 ? rect.height / cssHeight : 1;
        if (Math.abs(x - rect.left) > .5) lane.style.left = `${lane.offsetLeft + (x - rect.left) / scaleX}px`;
        if (Math.abs(y - rect.top) > .5) lane.style.top = `${lane.offsetTop + (y - rect.top) / scaleY}px`;
      }
    }
  }

  function scheduleArgusConversationLaneBoundary() {
    requestAnimationFrame(() => syncArgusConversationLaneBoundary());
  }

  const schematicViewerPanels = new Map();
  function schematicOnScreen(message) {
    const key = message?.request_id || message?.biggy_native_request_id;
    const panel = key && schematicViewerPanels.get(key);
    if (panel && !panel.isConnected) schematicViewerPanels.delete(key);
    return !!(panel?.isConnected && panel.getClientRects().length);
  }

  function argusConversationText(message) {
    if (message?.source === 'realtime_source_quotation' && message.answer_mode === 'indexed_source_evidence'
        && typeof message.content === 'string') {
      if (Array.isArray(message.citations) && message.citations.length) {
        if (message.schematic_presentation) return schematicOnScreen(message) ? 'The schematic is on screen.' : 'Schematic found.';
        return 'Source found.';
      }
      // Preserve the explicit no-evidence answer when there are no citations.
      return message.content.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1')
        .replace(/\*\*/g, '')
        .replace(/\\([\\`*_{}\[\]()#+.!<>|~-])/g, '$1')
        .replace(/\n{3,}/g, '\n\n').trim();
    }
    if (typeof window.__biggyPublicRealtimeAssistantText === 'function') {
      const projected = window.__biggyPublicRealtimeAssistantText(message);
      if (typeof projected === 'string' && projected) return projected;
    }
    let value = message && message.content;
    if (Array.isArray(value)) {
      value = value.map((part) => {
        if (typeof part === 'string') return part;
        return part && typeof part === 'object' ? (part.text || part.content || '') : '';
      }).join('\n');
    } else if (value && typeof value === 'object') {
      value = value.text || value.content || '';
    }
    return String(value || '')
      .replace(/```[\s\S]*?```/g, '[technical detail available in transcript]')
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1')
      .replace(/^#{1,6}\s+/gm, '')
      .replace(/[*_~`]+/g, '')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  }

  // Voice clients append private operator-channel instructions after the
  // owner's spoken words. Those instructions are model context, never
  // conversation content. Keep this boundary in the renderer as well as the
  // request path so older contaminated sessions are safe to display.
  function argusVisibleOwnerPrompt(message) {
    const text = argusConversationText(message).replace(/^\[GPT Codex coordinator\]\s*/i, '');
    if (!message || message.role !== 'user' || !text) return text;
    const owner = text.match(/Owner request:\s*([\s\S]*?)(?:[.!?]\s+(?:The relevant event date|Complete\b|Weather must use|Return only)|$)/i);
    if (owner) return owner[1].trim();
    const privateContextMarkers = [
      /\n\s*[—-]{4,}\s*library\s+matches\b/i,
      /\n\s*\[Voice PTT turn\b/i,
      /\n\s*\[Full spoken mode\b/i,
      /\n\s*Active Operator behavior\s*:/i,
    ];
    let boundary = text.length;
    privateContextMarkers.forEach((pattern) => {
      const match = pattern.exec(text);
      if (match) boundary = Math.min(boundary, match.index);
    });
    return text.slice(0, boundary).trim();
  }

  function argusConversationIdentity(message) {
    if (message?.role === 'user' && (message.coordinator_identity === 'gpt_codex'
        || /^\[GPT Codex coordinator\]\s*/i.test(String(message.content || '')))) {
      return { key: 'operator', label: 'GPT CODEX' };
    }
    if (!message || message.role === 'user') return { key: 'operator', label: 'PROMPT' };
    const identity = String(message.assistant_identity || '').toLowerCase();
    if (message.capability_owners?.pa === 'biggy') return { key: 'biggy', label: 'BIGGY' };
    if (message.capability_owners?.rag === 'argus') return { key: 'argus', label: 'A.R.G.U.S.' };
    if (identity === 'smedley' || message.voice_personality === 'smedley') {
      return { key: 'smedley', label: 'SMEDLEY' };
    }
    const isArgus = identity === 'argus' || identity === 'jarvis'
      || message.voice_personality === 'argus'
      || message.ask_argus_hard_bind || message.argus_response || message.argus_v1
      || message.ask_jarvis_hard_bind || message.jarvis_response || message.jarvis_v6;
    return isArgus ? { key: 'argus', label: 'A.R.G.U.S.' } : { key: 'biggy', label: 'BIGGY' };
  }

  // HOME dismisses a turn, including late completion/poll replies from that turn.
  let homeDismissedSession = '';
  let homeDismissedAt = 0;
  // A direct link to a saved OpenCode conversation should show its history.
  // HOME retains its normal dismissal behavior after this one boot reveal.
  const initialOpenCodeHistoryId = (location.pathname.match(/^\/session\/([A-Za-z0-9_-]+)\/?$/) || [])[1] || '';
  let initialOpenCodeHistoryPending = !!initialOpenCodeHistoryId;
  window.__biggyHomeDismissBaseline = function homeDismissBaseline(sid) {
    const s = String(sid || '');
    if (!homeDismissedAt || s !== homeDismissedSession) return { session: '', at: 0 };
    return { session: homeDismissedSession, at: homeDismissedAt };
  };

  function ownerTurnStamp(message) {
    if (!message) return 0;
    return Number(message.timestamp || message._ts || 0);
  }

  function governedOutgoingQuickReceiptActive(sid) {
    const sessionKey = String(sid || '').trim();
    const bound = biggySyncProgressBound;
    if (!sessionKey || bound.sid !== sessionKey || !bound.requestId) return false;
    const sync = biggySyncProgress;
    if (sync.sid === sessionKey && sync.data && sync.data.active) {
      const ack = sync.data.governed_quick_ack;
      const ackRid = String(ack && ack.request_id || '').trim();
      if (ackRid === bound.requestId && String(ack.spoken_text || '').trim()) return true;
    }
    try {
      if (typeof S !== 'undefined' && S && S.busy && S.session && S.session.session_id === sessionKey) {
        return true;
      }
    } catch (_) { /* S may be unavailable during tests */ }
    return false;
  }

  function clearHomeDismissForOutgoingTurn(sid) {
    const sessionKey = String(sid || '').trim();
    if (!sessionKey) return;
    homeDismissedSession = sessionKey;
    homeDismissedAt = 0;
  }

  function revealConversationLaneForOutgoingTurn(sid, requestId) {
    clearHomeDismissForOutgoingTurn(sid);
    window.__biggyBootHydrationPhase = false;
    const lane = ensureArgusConversationLane();
    if (lane) {
      delete lane.dataset.homeHidden;
      delete lane.dataset.historyView;
      delete lane.dataset.signature;
      lane.hidden = false;
    }
    if (requestId) bindGovernedQuickAckPoll(sid, requestId);
    renderArgusConversationLane();
  }
  window.__biggyRevealConversationLaneForOutgoingTurn = revealConversationLaneForOutgoingTurn;

  window.__biggyPresentNativeComposerCompletion = function presentNativeComposerCompletion(sid, requestId, response) {
    if (sid !== currentHermesSessionId() || S.activeProfile !== 'biggy' || S.session?.profile !== 'biggy'
        || typeof requestId !== 'string' || !requestId
        || response?.session_id !== sid || response.session?.session_id !== sid
        || response.voice_timing?.request_id !== requestId || response.delivery_state !== 'completed'
        || !Array.isArray(S.messages)) return false;
    const rows = S.messages;
    const turns = rows.filter(row => row?.role === 'user' || row?.role === 'assistant').slice(-2);
    const [question, answer] = turns;
    if (question?.role !== 'user' || answer?.role !== 'assistant' || answer.biggy_fast_voice_route !== true
        || answer.delivery_state !== 'completed' || answer.voice_timing?.request_id !== requestId
        || typeof answer.content !== 'string' || !answer.content.trim() || answer.content !== response.reply) return false;
    // The ordinary composer already verified its current session and Home
    // generation. Bind only its exact returned pair, without a timestamp guess.
    liveTurn.begin(rows.filter(row => row !== question && row !== answer));
    completionMessages = turns.map(row => ({...row, _current_turn: true}));
    completionMessagesSessionId = sid;
    revealConversationLaneForOutgoingTurn(sid);
    return true;
  };


  function isHomeDismissedTurn(messages, sid) {
    if (!homeDismissedAt || sid !== homeDismissedSession) return false;
    if (governedOutgoingQuickReceiptActive(sid)) return false;
    const owner = [...messages].reverse().find((message) => message?.role === 'user');
    if (!owner) return true;
    const stamp = ownerTurnStamp(owner);
    if (owner._pending && stamp > homeDismissedAt) return false;
    return stamp <= homeDismissedAt;
  }

  // Recover turns from persisted owner messages even when a phase poll was missed.
  let serverTurnFloor = Date.now() / 1000;
  let serverTurnSession = '';
  let documentProgressSignature = '';
  function adoptServerLiveTurn(messages, sid) {
    if (sid !== currentHermesSessionId() || isHomeDismissedTurn(messages, sid)) return;
    if (serverTurnSession && serverTurnSession !== sid) serverTurnFloor = Date.now() / 1000;
    serverTurnSession = sid;
    let index = -1;
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i] && messages[i].role === 'user') { index = i; break; }
    }
    const row = messages[index];
    const stamp = Number(row && row.timestamp || 0);
    if (!row || stamp <= serverTurnFloor) return;
    serverTurnFloor = stamp;
    if (documentProgressSignature) {
      document.getElementById('biggyRetrievedDocument')?.remove();
      clearRagTrace();
      setArgusRagPanelVisible(false, document.getElementById('biggyCockpitRag'), false);
      documentProgressSignature = '';
    }
    if (typeof liveTurn !== 'undefined') liveTurn.begin(messages.slice(0, index), stamp);
    completionMessages = messages.slice(index);
    completionMessagesSessionId = sid;
    const lane = ensureArgusConversationLane();
    if (lane) { delete lane.dataset.homeHidden; delete lane.dataset.signature; }
  }

  function showDocumentProgress(message) {
    if (window.__biggyBootHydrationPhase) return;
    if (!message || !message.document_progress) return;
    const signature = [currentHermesSessionId(), message._correlation_id, message.document_progress].join('|');
    if (signature === documentProgressSignature) return;
    documentProgressSignature = signature;
    invalidateTravelVisuals();
    const button = document.getElementById('biggyCockpitRag');
    setArgusRagPanelVisible(true, button, false);
    // Automatic retrieval shows the graph without covering the conversation with ingest tools.
    const overview = document.getElementById('biggyArgusRagOverview');
    if (overview) overview.hidden = true;
    if (button) {
      button.dataset.retrievalState = message.document_progress;
      button.setAttribute('aria-busy', String(!!message._live));
      button.title = message.document_progress === 'failed' ? 'Document retrieval failed' : 'RAG: ' + message.document_progress;
    }
    if (message.document_progress === 'retrieving') {
      clearRagTrace();
      document.getElementById('biggyRetrievedDocument')?.remove();
      return;
    }
    // Paths are highlighted only once the server has identified a real source.
    const source = String(message.active_document?.source || message.retrieval_receipt?.source || '');
    if (source) traceFromRagPayload(message);
    if (message.document_progress !== 'ready' || !source) return;
    document.getElementById('biggyRetrievedDocument')?.remove();
    const panel = document.createElement('section');
    panel.id = 'biggyRetrievedDocument';
    panel.setAttribute('aria-label', 'Retrieved document');
    panel.style.cssText = 'position:fixed;right:56px;top:70px;bottom:70px;width:min(560px,44vw);z-index:120;background:#080f15;border:1px solid #45616a;border-radius:6px;display:flex;flex-direction:column';
    const header = document.createElement('div');
    header.style.cssText = 'padding:8px;color:#bdeaff;display:flex;gap:8px';
    const label = document.createElement('span');
    label.style.flex = '1';
    label.textContent = (message.assistant_identity || 'RAG').toUpperCase() + ' · ' + source.split(/[\\/]/).pop();
    const close = document.createElement('button');
    close.textContent = '×'; close.setAttribute('aria-label', 'Close retrieved document');
    let viewerTimer;
    close.onclick = () => { clearTimeout(viewerTimer); panel.remove(); };
    header.append(label, close);
    const frame = document.createElement('iframe');
    frame.title = 'Retrieved document: ' + source;
    frame.style.cssText = 'width:100%;flex:1;border:0;background:white';
    const page = Number(message.active_document?.page_hint || message.retrieval_receipt?.pdf_page || 0);
    frame.src = '/api/biggy/rag-file?path=' + encodeURIComponent(source) + (page > 0 ? '#page=' + Math.floor(page) : '');
    const status = document.createElement('div');
    status.style.cssText = 'padding:6px 8px;color:#bdeaff';
    status.setAttribute('role', 'status');
    status.textContent = 'Document retrieved · opening viewer… ';
    const open = document.createElement('a');
    open.href = frame.src; open.target = '_blank'; open.rel = 'noopener';
    open.textContent = 'Open document directly';
    const viewerOwner = captureRoundTripOwner(message._correlation_id);
    const setViewerStatus = (state, text) => {
      if (!panel.isConnected) return;
      panel.dataset.viewerState = state;
      status.textContent = text + ' ';
      status.append(open);
      commitViewerStatus(viewerOwner, panel, state);
    };
    frame.onload = () => {
      clearTimeout(viewerTimer);
      // An iframe load event is not proof that a browser PDF renderer painted.
      let failed = false;
      try {
        const type = frame.contentDocument?.contentType || '';
        failed = /json|text\/plain/.test(type);
      } catch (_) { /* Native PDF viewers may be opaque. */ }
      setViewerStatus(failed ? 'error' : 'loaded', failed
        ? 'Document could not be displayed.'
        : 'Viewer loaded. If the page is blank, open the document directly.');
    };
    frame.onerror = () => { clearTimeout(viewerTimer); setViewerStatus('error', 'Viewer failed to load.'); };
    // Retain the verified trace through viewer loading and presentation.
    panel.append(header, frame, status); document.body.appendChild(panel);
    setViewerStatus('loading', 'Document retrieved · opening viewer…');
    viewerTimer = setTimeout(() => setViewerStatus('timeout', 'Viewer is taking longer than expected.'), 15000);
  }

  // An agent run can spend minutes in tool calls without assistant text, and the
  // lane renders only text, so the live stream is summarised here while it runs.
  let biggyWorkingSince = { stream: '', at: 0 };
  let biggyWorkingRefresh = 0;
  let biggySyncProgress = { sid: '', data: null, at: 0 };
  let biggySyncProgressInFlight = false;
  let biggySyncProgressBound = { sid: '', requestId: '' };
  const GOVERNED_QUICK_ACK_STORE_KEY = 'hermes-governed-quick-ack-v1';

  function governedQuickAckDispositionStore() {
    try {
      return JSON.parse(sessionStorage.getItem(GOVERNED_QUICK_ACK_STORE_KEY) || '{}');
    } catch (_) {
      return {};
    }
  }

  function governedQuickAckDisposition(sid, requestId) {
    const bucket = governedQuickAckDispositionStore()[String(sid || '')];
    if (!bucket || typeof bucket !== 'object') return null;
    return bucket[String(requestId || '')] || null;
  }

  function markGovernedQuickAckDisposition(sid, requestId, patch) {
    const sessionKey = String(sid || '').trim();
    const rid = String(requestId || '').trim();
    if (!sessionKey || !rid) return;
    const all = governedQuickAckDispositionStore();
    const bucket = { ...(all[sessionKey] || {}) };
    bucket[rid] = { ...(bucket[rid] || {}), ...patch, at: Date.now() };
    all[sessionKey] = bucket;
    try {
      sessionStorage.setItem(GOVERNED_QUICK_ACK_STORE_KEY, JSON.stringify(all));
    } catch (_) {}
  }

  function routeOutputMuted() {
    const routeBtn = document.getElementById('biggyAudioRoute');
    return !!(routeBtn && routeBtn.dataset && routeBtn.dataset.outputMuted === 'true');
  }
  window.__biggyRouteOutputMuted = routeOutputMuted;

  // Ephemeral display only; never write a generated draft into session history.
  window.__biggyClearApiVoiceDraft = function clearApiVoiceDraft(sid, turnId) {
    if (apiVoiceDraft?.sid === sid && (!turnId || apiVoiceDraft.turnId === turnId)) apiVoiceDraft = null;
  };
  function apiVoiceDraftProjection(sid, rows) {
    const draft = apiVoiceDraft;
    if (!draft) return null;
    if (draft.sid !== sid || S?.session?.session_id !== sid || S.session.profile !== 'biggy'
        || isHomeDismissedTurn(rows.length ? rows : draft.messages, sid)) {
      apiVoiceDraft = null; return null;
    }
    // A refresh can temporarily clear the transcript before its response arrives.
    if (!rows.length) return draft.messages;
    const user = [...rows].reverse().find(row => row?.role === 'user');
    const answer = [...rows].reverse().find(row => row?.role === 'assistant');
    if (user?.biggy_realtime?.turn_id !== draft.turnId || answer?.biggy_realtime?.turn_id !== draft.turnId
        || !['pending','uncertain'].includes(answer.biggy_realtime.state)) {
      apiVoiceDraft = null; return null;
    }
    const shown = answer.biggy_realtime.state === 'uncertain'
      ? 'Written answer (temporary; audio delivery unconfirmed):\n\n' + draft.text : draft.text;
    const projected = rows.map(row => row === answer ? {...row, content:shown, _biggyApiVoiceDraft:true} : row);
    draft.messages = projected.map(row => ({...row}));
    return projected;
  }
  window.__biggyPresentApiVoiceDraft = function presentApiVoiceDraft(sid, turnId, assistantText) {
    if (typeof assistantText !== 'string' || !assistantText || typeof S === 'undefined'
        || !Array.isArray(S.messages) || isHomeDismissedTurn(S.messages, sid)) return false;
    const ok = window.__biggyPresentApiVoiceTurn(sid, turnId);
    const state = completionMessages[1]?.biggy_realtime?.state;
    if (!ok || !['pending','uncertain'].includes(state)) return false;
    const shown = state === 'uncertain'
      ? 'Written answer (temporary; audio delivery unconfirmed):\n\n' + assistantText : assistantText;
    apiVoiceDraft = {sid, turnId, text:assistantText,
      messages:completionMessages.map((row,index) => index === 1
        ? {...row, content:shown, _biggyApiVoiceDraft:true} : {...row})};
    renderArgusConversationLane();
    return true;
  };

  function governedQuickAckMatchesBoundTurn(sid, requestId) {
    const boundSid = String(biggySyncProgressBound.sid || '').trim();
    const boundRid = String(biggySyncProgressBound.requestId || '').trim();
    if (!boundSid || !boundRid) return false;
    return boundSid === String(sid || '').trim() && boundRid === String(requestId || '').trim();
  }

  function maybePlayGovernedQuickAckFromSync(data, sid, requestId) {
    const ack = data && data.governed_quick_ack;
    if (!ack || !ack.queued) return;
    const rid = String(ack.request_id || requestId || '').trim();
    if (!rid || !governedQuickAckMatchesBoundTurn(sid, rid)) return;
    if (governedQuickAckDisposition(sid, rid)) return;
    if(ack.client_playback===true&&ack.delivery_lane==='browser_client'&&ack.state==='durable_handoff_received'){
      // The exact API handoff lease owns fixed ACK synthesis and its real media
      // receipt. A status observer must never issue another sidecar utterance.
      markGovernedQuickAckDisposition(sid,rid,{api_lease_phase:true,client_intent:false});
      revealConversationLaneForOutgoingTurn(sid,rid);requestAnimationFrame(renderArgusConversationLane);return;
    }
    const text = String(ack.spoken_text || '').trim();
    if (!text) return;
    if (ack.client_playback) {
      // Legacy typed/native queued_browser receipts have no audio lease.
      // Keep their accepted/thinking text visible without an unowned request.
      markGovernedQuickAckDisposition(sid,rid,{audio_not_requested:true,unowned_client_phase:true,client_intent:false});
      revealConversationLaneForOutgoingTurn(sid,rid);requestAnimationFrame(renderArgusConversationLane);return;
    }
    markGovernedQuickAckDisposition(sid, rid, { server_lane_receipt: true });
    revealConversationLaneForOutgoingTurn(sid, rid);
    requestAnimationFrame(renderArgusConversationLane);
  }

  function pttStatusInstance(pttStatus) {
    return String(
      (pttStatus && (pttStatus.ptt_instance || pttStatus.instance)) || '',
    ).trim().toLowerCase();
  }

  function pttLinkedSessionIdFromStatus(pttStatus) {
    const inst = pttStatusInstance(pttStatus) || 'biggy';
    const map = pttStatus && pttStatus.linked_sessions;
    if (map && typeof map === 'object' && !Array.isArray(map)) {
      const perInst = String(map[inst] || '').trim();
      if (perInst) return perInst;
    }
    return String(
      (pttStatus && pttStatus.linked_session_id) || (pttStatus && pttStatus.session_id) || '',
    ).trim();
  }
  window.__biggyPttLinkedSessionIdFromStatus = pttLinkedSessionIdFromStatus;

  function bindPedalProcessingQuickAck(pttStatus, sid, data) {
    const phase = String(pttStatus && pttStatus.phase || '').toLowerCase();
    if (phase !== 'processing') return;
    const instance = pttStatusInstance(pttStatus);
    if (instance !== 'biggy') return;
    const sessionKey = String(sid || '').trim();
    const visible = currentHermesSessionId();
    if (!isValidSessionId(sessionKey) || !isValidSessionId(visible) || sessionKey !== visible) return;
    const pedalSid = String(pttStatus.session_id || '').trim();
    if (pedalSid && pedalSid !== visible) return;
    const linked = pttLinkedSessionIdFromStatus(pttStatus);
    if (linked && linked !== visible) return;
    if (!data || !data.active) return;
    const floor = Number(pttProcessingTurnFloor || 0);
    const started = Number(data.started || 0);
    if (!floor || !started || started + 0.25 < floor) return;
    const ack = data.governed_quick_ack;
    if (!ack || !ack.queued) return;
    if (ack.client_playback) return;
    if (String(ack.delivery_lane || '').trim() !== 'smedley_server') return;
    const rid = String(ack.request_id || '').trim();
    if (!rid || !String(ack.spoken_text || '').trim()) return;
    if (governedQuickAckDisposition(visible, rid)) return;
    bindGovernedQuickAckPoll(visible, rid);
  }

  function bindGovernedQuickAckPoll(sid, requestId) {
    biggySyncProgressBound = {
      sid: String(sid || '').trim(),
      requestId: String(requestId || '').trim(),
    };
  }

  function clearGovernedQuickAckPoll(sid, requestId) {
    const sessionKey = String(sid || '').trim();
    const rid = String(requestId || '').trim();
    if (!sessionKey || !rid) return;
    if (
      biggySyncProgressBound.sid === sessionKey
      && biggySyncProgressBound.requestId === rid
    ) {
      biggySyncProgressBound = { sid: '', requestId: '' };
    }
  }
  window.__biggyBindGovernedQuickAckPoll = bindGovernedQuickAckPoll;
  window.__biggyClearGovernedQuickAckPoll = clearGovernedQuickAckPoll;

  // Pedal turns run on the synchronous chat path, which has no event stream.
  function pollBiggySyncProgress(sid, requestId, pttStatus) {
    if (requestId) bindGovernedQuickAckPoll(sid, requestId);
    if (biggySyncProgressInFlight || Date.now() - biggySyncProgress.at < 900) return;
    biggySyncProgressInFlight = true;
    fetch(`/api/biggy/sync-progress?session_id=${encodeURIComponent(sid)}`, { cache: 'no-store' })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        biggySyncProgress = { sid, data, at: Date.now() };
        bindPedalProcessingQuickAck(pttStatus, sid, data);
        if (data && data.active) {
          if (data.governed_quick_ack && governedQuickAckMatchesBoundTurn(sid, requestId || data.governed_quick_ack.request_id)) {
            revealConversationLaneForOutgoingTurn(sid, requestId || data.governed_quick_ack.request_id);
          }
          maybePlayGovernedQuickAckFromSync(data, sid, requestId);
          requestAnimationFrame(renderArgusConversationLane);
        }
      })
      .catch(() => {})
      .finally(() => { biggySyncProgressInFlight = false; });
  }
  window.__biggyPollSyncProgress = pollBiggySyncProgress;

  function biggyStreamRun(sid) {
    if (typeof S === 'undefined' || !S || !S.busy || !S.activeStreamId) return null;
    if (!S.session || S.session.session_id !== sid) return null;
    const inflight = (typeof INFLIGHT === 'object' && INFLIGHT) ? INFLIGHT[sid] : null;
    if (!inflight) return null;
    if (biggyWorkingSince.stream !== S.activeStreamId) biggyWorkingSince = { stream: S.activeStreamId, at: Date.now() };
    const live = (Array.isArray(inflight.messages) ? inflight.messages : [])
      .filter((message) => message && message.role === 'assistant' && message._live).pop();
    return {
      tools: Array.isArray(inflight.toolCalls) ? inflight.toolCalls : [],
      said: String(live?.content || '').trim(),
      secs: Math.max(0, Math.round((Date.now() - biggyWorkingSince.at) / 1000)),
    };
  }

  function biggySyncRun(sid) {
    const { data, at } = biggySyncProgress;
    if (biggySyncProgress.sid !== sid || !data || !data.active || Date.now() - at > 4000) return null;
    const ack = data.governed_quick_ack;
    let ackText = ack && ack.spoken_text ? String(ack.spoken_text).trim() : '';
    const ackRid = ack && ack.request_id ? String(ack.request_id).trim() : '';
    if (ackText && ackRid && !governedQuickAckMatchesBoundTurn(sid, ackRid)) ackText = '';
    const progressText = String(data.text || '').trim();
    return {
      tools: Array.isArray(data.tools) ? data.tools : [],
      said: ackText || progressText,
      ackText,
      secs: Math.max(0, Number(data.elapsed_s) || 0),
    };
  }

  function biggyAgentWorkingTurn(sid, lane) {
    if (!sid || lane.dataset.historyView === '1') return null;
    const run = biggyStreamRun(sid) || biggySyncRun(sid);
    if (!run) return null;
    const { said, secs } = run;
    const tools = run.tools.filter((tc) => tc && tc.name).slice(-6);
    const lines = [];
    const syncAck = String(run.ackText || '').trim();
    if (syncAck) lines.push(syncAck);
    lines.push(...tools.map((tc) => {
      const preview = String(tc.preview || tc.snippet || '').replace(/\s+/g, ' ').trim().slice(0, 90);
      if (!tc.done) return `▸ ${tc.name}${preview ? ` — ${preview}` : ''}…`;
      return tc.is_error ? `✗ ${tc.name} failed` : `✓ ${tc.name}`;
    }));
    if (said && !syncAck) lines.push('', said.slice(-1400));
    else if (said && syncAck && said !== syncAck) lines.push('', said.slice(-1400));
    return {
      identity: { key: 'biggy', label: 'BIGGY' },
      pending: true,
      index: 'working',
      reflexCorrelation: '',
      text: [`${tools.length || said ? 'Working' : 'Thinking'} · ${secs}s`, ...lines].join('\n'),
    };
  }

  function scheduleBiggyWorkingRefresh() {
    if (biggyWorkingRefresh) return;
    biggyWorkingRefresh = setTimeout(() => {
      biggyWorkingRefresh = 0;
      requestAnimationFrame(renderArgusConversationLane);
    }, 800);
  }

  // Source links use the server-qualified citation receipt, never Markdown/HTML
  // supplied in answer prose. The existing authenticated viewer owns opening.

  // Presentation ownership only: never grants capture, provider or tool authority.
  let documentPresentationSerial = 0, documentPresentationSurfaceSerial = 0, documentPresentationOwner = null, physicalDocumentIntent = null, physicalTextIntent = null;
  const documentPresentationOpened = new Set(), documentPresentationPending = new Map();
  document.addEventListener('toggle',event=>{if(event.target?.tagName==='DIALOG')documentPresentationSurfaceSerial++;},true);
  function documentPresentationContext(sid, serial, submission = false) {
    if (typeof S === 'undefined' || !S || S.activeProfile !== 'biggy' || S.session?.profile !== 'biggy'
        || S.session?.session_id !== sid || S.session.read_only || currentHermesSessionId() !== sid
        || document.hidden || (document.hasFocus && !document.hasFocus()) || (!submission && window.__biggyBootHydrationPhase === true)
        || window.__biggyPromptSelectionSerial?.() !== serial
        || biggyPlannerWorkspaceKind) return false;
    const panel=document.querySelector?.('main.main')?.dataset?.biggyHermesPanel;
    if((panel&&panel!=='chat')||document.querySelector?.('dialog[open]'))return false;
    for(const id of ['biggyTravelMapDialog','biggyProjectReviewDialog']){
      const node=document.getElementById(id);
      if(node&&!node.hidden&&!node.classList?.contains('is-collapsed')&&node.getClientRects?.().length)return false;
    }
    const lane = document.getElementById('biggyArgusConversationLane');
    return submission || (lane?.dataset?.historyView !== '1' && lane?.dataset?.homeHidden !== '1');
  }
  window.__biggyCaptureDocumentCompletion = function captureDocumentCompletion(sid, rid) {
    const serial = window.__biggyPromptSelectionSerial?.();
    if (typeof rid !== 'string' || !rid || !Number.isSafeInteger(serial) || !documentPresentationContext(sid,serial,true)) return null;
    return documentPresentationOwner = Object.freeze({kind:'typed',sid,rid,serial,surface:documentPresentationSurfaceSerial,workspace:S.session.workspace||'',generation:++documentPresentationSerial});
  };
  function rememberPhysicalDocumentIntent(intent, current) {
    const serial = window.__biggyPromptSelectionSerial?.();
    if (!intent || !Number.isSafeInteger(serial) || !current()
        || typeof S === 'undefined' || !S || S.activeProfile !== 'biggy'
        || S.session?.read_only || document.hidden
        || biggyPlannerWorkspaceKind
        || S.session?.session_id !== intent.session_id || S.session?.profile !== 'biggy'
        || currentHermesSessionId() !== intent.session_id
        || !['press_id','selection_epoch','controller_id','client_id'].every(k=>typeof intent[k]==='string'&&intent[k])) return;
    const panel = document.querySelector?.('main.main')?.dataset?.biggyHermesPanel;
    if (panel && panel !== 'chat') return;
    // Conversation text has no document auto-open surface requirement. A prior
    // route panel may remain open during a new, exactly owned physical turn.
    physicalTextIntent = Object.freeze({sid:intent.session_id,serial,pressId:intent.press_id,
      selectionEpoch:intent.selection_epoch,current});
    if (!documentPresentationContext(intent.session_id,serial,true)) return;
    if (physicalDocumentIntent?.pressId === intent.press_id && physicalDocumentIntent?.selectionEpoch === intent.selection_epoch) return;
    physicalDocumentIntent = Object.freeze({sid:intent.session_id,serial,surface:documentPresentationSurfaceSerial,workspace:S.session.workspace||'',pressId:intent.press_id,
      selectionEpoch:intent.selection_epoch,controllerId:intent.controller_id,clientId:intent.client_id,
      current,generation:++documentPresentationSerial});
    documentPresentationOwner = null;
  }
  function capturePhysicalDocumentCompletion(sid,row,epoch) {
    const p = physicalDocumentIntent;
    if (!p || p.sid !== sid || p.generation !== documentPresentationSerial || !p.current()
        || p.surface!==documentPresentationSurfaceSerial || p.workspace!==(S.session.workspace||'')
        || !documentPresentationContext(sid,p.serial) || !liveTurn.bound() || liveTurn.serial() !== epoch
        || row?.biggy_physical_press_id !== p.pressId || row?.biggy_physical_selection_epoch !== p.selectionEpoch
        || typeof row?.request_id !== 'string' || !row.request_id) return null;
    return documentPresentationOwner = Object.freeze({kind:'pedal',sid,rid:row.request_id,serial:p.serial,surface:p.surface,workspace:p.workspace,
      generation:p.generation,epoch,physical:p});
  }
  function documentPresentationSource(row) {
    return JSON.stringify([row.content,row.request_id,row._correlation_id,row.biggy_physical_press_id,
      row.biggy_physical_selection_epoch,row.schematic_presentation,(row.citations||[]).map(c=>[c.source,c.source_hash,c.generation,c.pdf_page,c.physical_page,c.support])]);
  }
  function schematicPresentationLink(row) {
    const selected = row?.schematic_presentation;
    if (row?.source !== 'realtime_source_quotation' || !selected || !Number.isSafeInteger(selected.pdf_page)
        || selected.pdf_page < 1 || !Array.isArray(row.citations)) return null;
    const matches = row.citations.filter(c => c && c.source === selected.source && c.source_hash === selected.source_hash
      && c.generation === selected.generation && c.pdf_page === selected.pdf_page);
    if (!matches.length || typeof selected.source !== 'string') return null;
    const expected = '/api/biggy/rag/preview/' + selected.source.split('/').map(encodeURIComponent).join('/') + '#page=' + selected.pdf_page;
    const links = argusQualifiedSourceLinks(row).filter(link => link.href === expected);
    return links.length === 1 ? links[0] : null;
  }
  function presentationLink(row) {
    if (row?.backend === 'argus_document_location' && row.answer_mode === 'document_location') {
      const links = argusQualifiedSourceLinks(row);
      return links.length === 1 ? links[0] : null;
    }
    return schematicPresentationLink(row);
  }
  async function autoPresentQualifiedDocument(payload,owner) {
    if (!owner || documentPresentationOwner !== owner || owner.generation !== documentPresentationSerial
        || owner.surface!==documentPresentationSurfaceSerial || owner.workspace!==(S.session.workspace||'')
        || !documentPresentationContext(owner.sid,owner.serial)) return false;
    const rows = owner.kind === 'typed' ? S.messages : completionMessages;
    if (!Array.isArray(rows) || (owner.kind === 'pedal' && completionMessagesSessionId !== owner.sid)) return false;
    if (owner.kind === 'typed' && (payload?.session_id !== owner.sid || payload?.request_id !== owner.rid)) return false;
    const matched = rows.filter(r=>r?.role==='assistant'&&r.request_id===owner.rid);
    if (matched.length !== 1) return false;
    const row=matched[0];
    if (!presentationLink(row)
        || (row.backend === 'argus_document_location' && owner.kind==='typed'
            && typeof payload.reply==='string' && row.content!==payload.reply)) return false;
    if (owner.kind==='pedal' && (row.biggy_physical_press_id!==owner.physical.pressId
        || row.biggy_physical_selection_epoch!==owner.physical.selectionEpoch || !owner.physical.current())) return false;
    const link=presentationLink(row);
    if (!link || !/\.pdf#page=[1-9][0-9]*$/i.test(link.href)) return false;
    const source=documentPresentationSource(row),key=JSON.stringify([owner.sid,owner.rid,row._correlation_id,link.href,source]);
    const current=()=>documentPresentationOwner===owner&&owner.generation===documentPresentationSerial
      &&owner.surface===documentPresentationSurfaceSerial&&owner.workspace===(S.session.workspace||'')&&documentPresentationContext(owner.sid,owner.serial)
      &&(owner.kind!=='pedal'||(physicalDocumentIntent===owner.physical&&owner.physical.current()&&liveTurn.serial()===owner.epoch))
      &&(()=>{const now=owner.kind==='typed'?S.messages:completionMessages;
        const exact=Array.isArray(now)?now.filter(r=>r?.role==='assistant'&&r.request_id===owner.rid):[];
        return exact.length===1&&documentPresentationSource(exact[0])===source
          &&presentationLink(exact[0])?.href===link.href;})();
    if (!current() || documentPresentationOpened.has(key)) return false;
    if (documentPresentationPending.has(key)) return documentPresentationPending.get(key);
    const pending=(async()=>{
      await documentViewerReady;
      if (!current() || window.BiggyDocumentViewer?.supportsInlineRagPdf !== true) return false;
      const previous=new Set(document.querySelectorAll('.biggy-document-window'));
      const accepted=window.BiggyDocumentViewer.open(link.href,link.label);
      if (accepted !== true) return false;
      const opened=[...document.querySelectorAll('.biggy-document-window')].filter(panel=>!previous.has(panel));
      if (opened.length===1) { schematicViewerPanels.set(owner.rid,opened[0]); renderArgusConversationLane(); }
      documentPresentationOpened.add(key);
      if(documentPresentationOpened.size>128)documentPresentationOpened.delete(documentPresentationOpened.values().next().value);
      return true;
    })();
    documentPresentationPending.set(key,pending);
    try{return await pending;}finally{documentPresentationPending.delete(key);}
  }
  window.__biggyCompleteDocumentPresentation = owner => autoPresentQualifiedDocument({session_id:owner?.sid,request_id:owner?.rid},owner).catch(()=>false);

  function argusQualifiedSourceLinks(message) {
    const quotations = message?.backend === 'qualified_library_reader' && message.answer_mode === 'source_quotations';
    const location = message?.backend === 'argus_document_location' && message.answer_mode === 'document_location';
    const binding = message?.quotation_binding;
    const evidence = message?.source === 'realtime_source_quotation' && message.answer_mode === 'indexed_source_evidence'
      && message.retrieval_verified === true && message.answer_verified === false
      && message.assistant_identity === 'argus' && message.argus_response === true
      && typeof message.biggy_native_request_id === 'string' && message.biggy_native_request_id.length > 0
      && message.voice_timing?.request_id === message.biggy_native_request_id
      && binding && ['original_input_sha256','quotation_result_sha256','core_disposition_sha256','coordinator_sha256']
        .every(key => /^[a-f0-9]{64}$/.test(binding[key] || ''));
    if (!message || message.role !== 'assistant' || (!evidence && message.document_route !== true)
        || (!quotations && !location && !evidence) || message.model_used !== null
        || !Array.isArray(message.citations)) return [];
    const receipt = message.retrieval_receipt;
    if (location && (!receipt || receipt.backend !== 'argus_document_location' || receipt.transport !== 'argus_rag'
        || receipt.model_used !== null || message.assistant_identity !== 'argus' || message.argus_response !== true
        || typeof message.request_id !== 'string' || !message.request_id || receipt.request_id !== message.request_id
        || typeof message._correlation_id !== 'string' || !message._correlation_id || receipt.correlation_id !== message._correlation_id
        || !Array.isArray(receipt.citations) || receipt.citations.length !== message.citations.length)) return [];
    const links = [], seen = new Set();
    message.citations.slice(0, 16).forEach((citation, index) => {
      if (!citation || citation.quality_state !== 'verified'
          || !/^[a-f0-9]{64}$/.test(citation.source_hash || '')
          || !/^[a-f0-9]{32}$/.test(citation.generation || '')) return;
      const source = citation.source;
      if (typeof source !== 'string' || !source || source.length > 2048
          || /[\\\x00-\x1f\x7f:]/.test(source)
          || source.split('/').some((part) => !part || part === '.' || part === '..')
          || !/\.(pdf|docx?)$/i.test(source)) return;
      const page = citation.pdf_page;
      if (/\.pdf$/i.test(source) && (!Number.isSafeInteger(page) || page < 1)) return;
      if (location && (!/\.pdf$/i.test(source) || /[%?#]/.test(source) || citation.citation_only !== true
          || citation.physical_page !== page || citation.source_sha256 !== citation.source_hash
          || typeof citation.support !== 'string' || !citation.support.trim()
          || ['source', 'source_hash', 'source_sha256', 'generation', 'quality_state', 'pdf_page', 'physical_page',
            'printed_page', 'project', 'citation_only', 'support'].some((key) => citation[key] !== receipt.citations[index]?.[key]))) return;
      const locator = Number.isSafeInteger(page) && page > 0 ? '#page=' + page : '';
      const href = '/api/biggy/rag/preview/' + source.split('/').map(encodeURIComponent).join('/') + locator;
      if (seen.has(href)) return;
      seen.add(href);
      links.push({ href, label: source.split('/').pop() + (locator ? ' · PDF page ' + page : ''),
        ...(location ? { text: citation.support + ' — PDF page ' + page } : {}) });
    });
    return links;
  }

  function paperclipConversationTask(message) {
    if (message.role !== 'assistant' || typeof message.content !== 'string') return null;
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
    const voice = message.biggy_realtime, assignment = voice?.paperclip_assignment;
    if (assignment?.schema === 'biggy.voice-paperclip.v1' && assignment.turn_id === voice.turn_id
        && /^v_[a-f0-9]{28}$/.test(voice.turn_id) && /^h_[a-f0-9]{28}$/.test(assignment.voice_request_id)
        && uuid.test(assignment.native_request_id) && uuid.test(assignment.native_turn_id)
        && uuid.test(assignment.task_id) && /^BIGGY-[1-9][0-9]{0,9}$/.test(assignment.identifier)
        && ['completed', 'uncertain', 'interrupted'].includes(voice.state)) {
      return {text:argusConversationText(message),identifier:assignment.identifier,taskId:assignment.task_id};
    }
    if (message.execution_backend !== 'paperclip_coordinator'
        || message.biggy_fast_voice_route !== true || message.delivery_state !== 'completed') return null;
    if (!uuid.test(message.voice_timing?.request_id || '')) return null;
    const match = /^(Paperclip (BIGGY-[1-9][0-9]{0,9}) · [^\r\n]+?) \[Review in Paperclip\]\(\/paperclip\/biggy-coordination\?task=([0-9a-f-]{36})\)$/.exec(message.content);
    return match && uuid.test(match[3]) ? {text:match[1],identifier:match[2],taskId:match[3]} : null;
  }

  function appendPaperclipConversationTask(article, task) {
    const sources = document.createElement('div');
    sources.className = 'biggy-argus-dialog-sources';
    const link = document.createElement('a');
    link.href = '/paperclip/biggy-coordination?task=' + task.taskId + '&issue=' + task.identifier;
    link.textContent = 'Open ' + task.identifier + ' in Paperclip';
    link.style.color = 'inherit';
    const feedback = document.createElement('span');
    feedback.setAttribute('role', 'status');
    link.addEventListener('click', (event) => {
      event.preventDefault();
      if (!event.isTrusted) return;
      const opened = !document.dispatchEvent(new CustomEvent('biggy:paperclip-issue-request', {
        cancelable:true, detail:{taskId:task.taskId,identifier:task.identifier,returnFocus:link},
      }));
      feedback.textContent = opened ? '' : ' Paperclip is unavailable in this conversation view.';
    });
    sources.append(link, feedback);
    article.appendChild(sources);
  }

  function appendArgusSourceLinks(body, turns) {
    const articles = body.querySelectorAll('article');
    turns.forEach((turn, index) => {
      if (!turn.sourceLinks?.length || !articles[index] || articles[index].querySelector('.biggy-argus-dialog-sources')) return;
      const sources = document.createElement('div');
      sources.className = 'biggy-argus-dialog-sources';
      sources.setAttribute('aria-label', 'Verified cited sources');
      turn.sourceLinks.forEach((source) => {
        const link = document.createElement('a');
        link.href = source.href;
        link.textContent = 'Open cited source: ' + source.label;
        link.style.display = 'block';
        link.style.color = 'inherit';
        sources.appendChild(link);
      });
      articles[index].appendChild(sources);
    });
  }

  // The audio/delivery wrapper remains in durable history for receipts. Only
  // hide it from the lane when a committed Argus row binds the same exact
  // owner turn and repeats the identical spoken result immediately after it.
  function isBoundArgusDeliveryWrapper(message, index, source, sessionId) {
    if (!Array.isArray(source) || !message || message.role !== 'assistant' || message.source
        || !['completed', 'displayed'].includes(message.biggy_realtime?.state)) return false;
    const user = source[index - 1], result = source[index + 1], binding = result?.voice_source_binding;
    const turn = message.biggy_realtime?.turn_id;
    if (!user || user.role !== 'user' || user.biggy_realtime?.turn_id !== turn
        || !/^v_[a-z0-9]{28}$/.test(turn || '') || !result || result.role !== 'assistant'
        || !['realtime_document_location', 'realtime_source_quotation'].includes(result.source)
        || result.assistant_identity !== 'argus' || result.argus_response !== true
        || binding?.schema !== 'biggy.voice-source-binding.v1' || binding.session_id !== sessionId
        || binding.turn_id !== turn || !/^h_[a-z0-9]{28}$/.test(binding.request_id || '')
        || binding.request_id !== result.biggy_native_request_id
        || binding.request_id !== result.voice_timing?.request_id
        || !/^[a-f0-9]{64}$/.test(binding.decision_sha256 || '')) return false;
    return typeof message.content === 'string' && !!message.content
      && typeof result.spoken_text === 'string' && message.content === result.spoken_text;
  }

  function physicalCommittedTextProjection(sid, rows) {
    if (typeof S === 'undefined' || !S || S.activeProfile !== 'biggy'
        || S.session?.profile !== 'biggy' || S.session?.session_id !== sid
        || currentHermesSessionId() !== sid || S.session.read_only || document.hidden
        || !Array.isArray(rows) || !Array.isArray(S.messages)) return rows;
    const userRow = [...rows].reverse().find(row => row?.role === 'user');
    const answer = [...rows].reverse().find(row => row?.role === 'assistant');
    const currentUser = [...S.messages].reverse().find(row => row?.role === 'user');
    const currentAnswer = [...S.messages].reverse().find(row => row?.role === 'assistant');
    const turnId = answer?.biggy_realtime?.turn_id;
    if (!/^v_[a-z0-9]{28}$/.test(turnId || '') || userRow?.biggy_realtime?.turn_id !== turnId
        || currentUser?.biggy_realtime?.turn_id !== turnId || currentAnswer?.biggy_realtime?.turn_id !== turnId) return rows;
    // Only this physical Core-read pair owns this projection. Browser drafts
    // and their uncertain-delivery wording retain their existing renderer.
    if ([userRow, answer, currentUser, currentAnswer].some(row => row?.biggy_realtime?.transport !== 'physical_pedal')
        || answer.source !== 'realtime_core_read' || currentAnswer.source !== 'realtime_core_read'
        || [userRow, currentUser, currentAnswer].some(row =>
          row.biggy_realtime.physical_press_id !== answer.biggy_realtime.physical_press_id
          || row.biggy_realtime.selection_epoch !== answer.biggy_realtime.selection_epoch)) return rows;
    // A terminal canonical refresh beats any earlier pending display snapshot.
    if (currentAnswer.biggy_realtime.state !== 'pending') {
      return rows.map(row => row === answer ? currentAnswer : row);
    }
    const selected = [userRow, answer];
    const user = selected[0], answerRow = selected.at(-1);
    const um = user?.biggy_realtime, am = answerRow?.biggy_realtime;
    const receipt = answerRow?.core_result_receipt;
    const rid = answerRow?.voice_timing?.request_id;
    const physical = physicalTextIntent;
    const showCommittedText = selected.length === 2
      && um?.transport === 'physical_pedal' && am?.transport === 'physical_pedal'
      && am.state === 'pending' && !answerRow.content
      && currentAnswer.biggy_realtime.physical_press_id === am.physical_press_id
      && currentAnswer.biggy_realtime.selection_epoch === am.selection_epoch
      && currentAnswer.voice_timing?.request_id === rid
      && currentAnswer.spoken_text === answerRow.spoken_text
      && currentAnswer.source === answerRow.source
      && currentAnswer.core_result_receipt?.correlation_id === rid
      && currentAnswer.core_result_receipt?.idempotency_key === rid
      && currentAnswer.core_result_receipt?.response_status === 'COMPLETED'
      && currentAnswer.core_result_receipt?.operation_id === receipt?.operation_id
      && physical?.sid === sid && physical.serial === window.__biggyPromptSelectionSerial?.()
      && physical.current()
      && physical.pressId === am.physical_press_id && physical.selectionEpoch === am.selection_epoch
      && typeof am.physical_press_id === 'string' && !!am.physical_press_id
      && um.physical_press_id === am.physical_press_id
      && typeof am.selection_epoch === 'string' && !!am.selection_epoch
      && um.selection_epoch === am.selection_epoch
      && answerRow.source === 'realtime_core_read'
      && /^h_[a-z0-9]{28}$/.test(rid || '')
      && receipt?.response_status === 'COMPLETED'
      && receipt.correlation_id === rid && receipt.idempotency_key === rid
      && answerRow._correlation_id === rid
      && typeof receipt.operation_id === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(receipt.operation_id)
      && typeof answerRow.spoken_text === 'string'
      && answerRow.spoken_text.trim().length > 0 && answerRow.spoken_text.length <= 24000;
    return showCommittedText ? rows.map(row => row === answerRow
      ? {...row, content:row.spoken_text} : row) : rows;
  }

  window.__biggyDialogueFilter = formatBiggyProjectReviewDialogTurns;
  function renderArgusConversationLane() {
    window.dispatchEvent(new CustomEvent('biggy:dialogue-history'));
    const lane = ensureArgusConversationLane();
    if (!lane) return;
    const activeSid = currentHermesSessionId();
    const nativeOpenCode = typeof S !== 'undefined' && S.session?.agent_runtime === 'opencode';
    const voiceDraft = apiVoiceDraftProjection(activeSid,
      (typeof S !== 'undefined' && Array.isArray(S.messages)) ? S.messages : []);
    const stored = voiceDraft || ((
      (!nativeOpenCode || S.messages.length === 0) && completionMessagesSessionId
      && (completionMessagesSessionId === activeSid)
      && Array.isArray(completionMessages)
    )
      ? completionMessages
      : ((typeof S !== 'undefined' && S && Array.isArray(S.messages)) ? S.messages : []));
    if (initialOpenCodeHistoryPending && nativeOpenCode && activeSid === initialOpenCodeHistoryId && stored.length) {
      initialOpenCodeHistoryPending = false;
      clearHomeDismissForOutgoingTurn(activeSid);
      delete lane.dataset.homeHidden;
      delete lane.dataset.signature;
      lane.dataset.historyView = '1';
    }
    const historyView = lane.dataset.historyView === '1';
    const heading = lane.querySelector('.biggy-argus-conversation-heading');
    if (heading) heading.textContent = historyView ? 'CONVERSATION // HISTORY' : 'CONVERSATION // LIVE';
    const source = historyView || nativeOpenCode ? stored
      : physicalCommittedTextProjection(activeSid, liveTurn.visible(stored));
    if (isHomeDismissedTurn(source, activeSid)) {
      lane.hidden = true;
      lane.dataset.homeHidden = '1';
      syncNativeTranscriptPresentation(lane);
      return;
    }
    if (governedOutgoingQuickReceiptActive(activeSid)) {
      delete lane.dataset.homeHidden;
    }
    if (window.__biggyRoundTrip) window.__biggyRoundTrip.view(activeSid, lane.dataset.historyView === '1' ? [] : source);
    showDocumentProgress([...source].reverse().find((message) => message && message.role === 'assistant'));
    const working = biggyAgentWorkingTurn(activeSid, lane);
    const visible = source.filter((message, index) => message
      && (message.role === 'user' || message.role === 'assistant')
      && !message.tool_only && !message._hidden && !(working && message._live && !message._biggyApiVoiceDraft)
      && !isBoundArgusDeliveryWrapper(message, index, source, activeSid));
    // Rendering the conversation is presentation-only. Visual ownership is
    // applied at the direct-response or PTT-session completion boundary, not
    // repeatedly from this timer-driven transcript decorator.
    const turns = visible.slice(-8).flatMap((message, index) => {
      const identity = argusConversationIdentity(message);
      const pending = !!(message.ask_argus_pending || message.ask_jarvis_pending || message._live);
      const selectedSchematic = pending ? null : schematicPresentationLink(message);
      const sourceLinks = pending ? [] : selectedSchematic ? [selectedSchematic] : argusQualifiedSourceLinks(message);
      const locationText = message.backend === 'argus_document_location' && message.answer_mode === 'document_location' && sourceLinks.length
        ? (message.retrieval_receipt?.discovery?.wiring === true
          ? (schematicOnScreen(message) ? 'The schematic is on screen.' : 'Schematic found.')
          : 'Located in the original document:\n' + sourceLinks.map((link) => link.text).join('\n')) : null;
      const paperclipTask = pending ? null : paperclipConversationTask(message);
      const raw = message.role === 'user'
        ? argusVisibleOwnerPrompt(message)
        : paperclipTask?.text ?? locationText ?? (nativeOpenCode ? String(message.content || '') : argusConversationText(message));
      const text = pending && !raw ? 'Tracing the retrieval path…' : raw;
      const result = [];
      const ackText = String(message && message._ack_spoken_text || '').trim();
      if (message.role === 'assistant'
          && (message.ask_argus_hard_bind || message.ask_jarvis_hard_bind) && ackText) {
        result.push({ identity: { key: 'biggy', label: 'BIGGY' }, pending: false, text: ackText.slice(0, 1400), index: `${index}-ack`, key: JSON.stringify(['ack',message.request_id||message._correlation_id||'',message.timestamp||0]) });
      }
      // The lane is independently scrollable.  Keep the complete response in
      // the transcript so the displayed story and the spoken story cannot
      // diverge merely because the answer crossed an arbitrary character cap.
      const reflexCorrelation = message.role === 'assistant' ? String(message._correlation_id || '') : '';
      const key = JSON.stringify([message.role, message.request_id || message.biggy_native_request_id || message.biggy_realtime?.turn_id || '', message.timestamp || 0, message._correlation_id || '']);
      result.push({ identity, pending, text, index, key, reflexCorrelation, sourceLinks, paperclipTask });
      return result;
    }).filter((turn) => turn.text);
    if (working && !visible.some((message) => message.ask_argus_pending || message.ask_jarvis_pending)) {
      turns.push(working);
      scheduleBiggyWorkingRefresh();
    }
    const signature = JSON.stringify([activeSid, turns.map(turn => [turn.key, turn.identity.key, turn.identity.label, turn.pending, turn.text, turn.reflexCorrelation, turn.sourceLinks, turn.paperclipTask])]);
    if (lane.dataset.signature === signature) {
      if (window.__coreReflexDecorate) window.__coreReflexDecorate(lane, activeSid);
      if (lane.dataset.homeHidden === '1') lane.hidden = true;
      syncNativeTranscriptPresentation(lane);
      noteDialogAfterPaint(activeSid, lane);
      return;
    }
    lane.dataset.signature = signature;
    // Measuring the composer forces a complete layout pass. Do it only when
    // the visible transcript actually changed, never on the background
    // heartbeat while the 3D canvas is rendering.
    lane.hidden = turns.length === 0 || lane.dataset.homeHidden === '1';
    syncNativeTranscriptPresentation(lane);
    syncArgusConversationLaneBoundary(lane);
    const body = lane.querySelector('.biggy-argus-conversation-turns');
    if (!body) return;
    const existing = new Map([...body.children].map(node => [node.dataset.turnKey,node]));
    const keep = new Set();
    turns.forEach((turn, ordinal) => {
      const turnKind = String(turn.index).endsWith('-ack') ? 'ack' : (turn.identity.key === 'operator' ? 'prompt' : 'answer');
      const key = turn.key || 'working:' + ordinal;
      let article = existing.get(key);
      if (!article) article = document.createElement('article');
      keep.add(article); article.dataset.turnKey = key;
      const rendered = JSON.stringify([turnKind,turn.identity,turn.pending,turn.text,turn.reflexCorrelation,turn.sourceLinks,turn.paperclipTask]);
      if (article.dataset.rendered !== rendered) {
      article.dataset.turnKind = turnKind; article.dataset.reflexCorrelation = turn.reflexCorrelation || '';
      article.className = `biggy-argus-dialog is-${turn.identity.key}${turn.pending ? ' is-pending' : ''}`;
      article.innerHTML = ''
      + `<div class="biggy-argus-dialog-role">${esc(turn.identity.label)}${turn.pending ? ' // WORKING' : ''}</div>`
      + `<div class="biggy-argus-dialog-copy">${esc(turn.text).replace(/\n/g, '<br>')}</div>`
      ;
      if (turn.paperclipTask) appendPaperclipConversationTask(article, turn.paperclipTask);
      article.dataset.rendered = rendered;
      }
      if (body.children[ordinal] !== article) body.insertBefore(article, body.children[ordinal] || null);
    });
    for (const node of [...body.children]) if (!keep.has(node)) node.remove();
    appendArgusSourceLinks(body, turns);
    // Native retained Listen remains available elsewhere; no conversation-row controls.
    if (window.__coreReflexDecorate) window.__coreReflexDecorate(lane, activeSid);
    body.scrollTop = body.scrollHeight;
    noteDialogAfterPaint(activeSid, lane);
  }

  function noteDialogAfterPaint(activeSid, lane) {
    const body = lane?.querySelector?.('.biggy-argus-conversation-turns');
    if (!body) return;
    const article = [...body.querySelectorAll('article[data-turn-kind="answer"]')].reverse()
      .find((node) => !node.classList.contains('is-pending') && node.getAttribute('data-reflex-correlation'));
    if (!article) return;
    const owner = captureRoundTripOwner(article.getAttribute('data-reflex-correlation'));
    presentSurfaceWhenVisible(owner, article, 'dialog', {useful: true, outcome: 'ready'});
  }

  function captureRoundTripOwner(correlation) {
    const sid = currentHermesSessionId();
    const gen = window.__biggyRoundTrip?.generation?.(sid);
    return {sid, correlation: String(correlation || ''), id: gen?.id || 0};
  }

  function surfaceVisible(node) {
    if (!node || node.isConnected === false) return false;
    for (let cur = node; cur; cur = cur.parentElement || cur.parentNode) {
      if (cur.hidden || cur.dataset?.homeHidden === '1') return false;
      if (cur === document.body || cur === document.documentElement) break;
    }
    const rect = typeof node.getBoundingClientRect === 'function' ? node.getBoundingClientRect() : null;
    return !!rect && rect.width > 0 && rect.height > 0;
  }

  const surfaceRetries = new WeakMap();

  function presentSurfaceWhenVisible(owner, node, kind, detail) {
    if (!owner || !owner.id || !owner.correlation || !node) return;
    const key = `${owner.id}|${owner.correlation}|${kind}`;
    const pending = surfaceRetries.get(node) || new Set();
    if (pending.has(key)) return;
    pending.add(key);
    surfaceRetries.set(node, pending);
    const stop = () => { pending.delete(key); };
    // Retry until visible, detached, or the request changes. The monitor ignores marks after its deadline.
    const check = () => requestAnimationFrame(() => requestAnimationFrame(() => {
      const current = window.__biggyRoundTrip?.generation?.(owner.sid);
      if (!current || current.id !== owner.id || current.correlation !== owner.correlation) { stop(); return; }
      if (node.isConnected === false) { stop(); return; }
      if (!surfaceVisible(node)) { check(); return; }
      stop();
      window.__biggyRoundTrip?.presented?.(owner.sid, owner.correlation, kind, Object.assign({id: owner.id}, detail));
    }));
    check();
  }

  function finishOwnedSurface(owner, kind, detail) {
    if (!owner || !owner.id || !owner.correlation) return;
    window.__biggyRoundTrip?.presented?.(owner.sid, owner.correlation, kind, Object.assign({id: owner.id}, detail));
  }

  function commitViewerStatus(owner, panel, state) {
    if (!owner) return;
    window.__biggyRoundTrip?.viewer?.(owner, state);
    if (state === 'loaded') presentSurfaceWhenVisible(owner, panel, 'viewer', {useful: true, outcome: 'ready'});
    else if (state === 'error') finishOwnedSurface(owner, 'viewer', {outcome: 'error'});
    else if (state === 'timeout') finishOwnedSurface(owner, 'viewer', {outcome: 'unavailable'});
  }

  window.__biggyRenderArgusConversationLaneNow = renderArgusConversationLane;

  // API Voice owns only this exact current session/turn presentation. It cannot
  // publish arbitrary rows, alter durable history, or rebind the physical pedal.
  function physicalHandoffPresentationRows(sid, requestId, rows) {
    const p = physicalDocumentIntent;
    if (!Array.isArray(rows) || S.session?.session_id !== sid || S.activeProfile !== 'biggy' || S.session?.profile !== 'biggy') return null;
    if (!p || p.sid !== sid || p.serial !== window.__biggyPromptSelectionSerial?.()
        || p.generation !== documentPresentationSerial || !p.current()) return null;
    const finals = rows.filter(row => row?.role === 'assistant' && row.request_id === requestId
      && row.biggy_physical_press_id === p.pressId && row.biggy_physical_selection_epoch === p.selectionEpoch);
    if (finals.length !== 1) return null;
    const wrappers = rows.filter(row => { const m=row?.biggy_realtime,d=m?.handoff_disposition;
      return row?.role === 'assistant' && m?.transport === 'physical_pedal' && m.state === 'transferred'
        && m.physical_press_id === p.pressId && m.selection_epoch === p.selectionEpoch
        && d?.session_id === sid && d.request_id === requestId && d.turn_id === m.turn_id && d.state === 'completed'; });
    // The coordinator commits a verified document before managed speech ends.
    // Its exact turn, press, selection and decision binding remains required;
    // a pending wrapper may therefore present the document during speech.
    if (!wrappers.length) {
      const final=finals[0],b=final.biggy_coordinator_binding;
      const documentBound = final.backend==='argus_document_location' && final.answer_mode==='document_location'
        && b?.schema==='biggy.voice-document-binding.v1';
      const evidenceBound = final.source==='realtime_source_quotation' && !!schematicPresentationLink(final)
        && b?.schema==='biggy.voice-evidence-document-binding.v1';
      if ((!documentBound&&!evidenceBound)||b.session_id!==sid||b.request_id!==requestId
          ||b.physical_press_id!==p.pressId||b.selection_epoch!==p.selectionEpoch
          ||typeof b.turn_id!=='string'||!/^v_[a-z0-9]{28}$/.test(b.turn_id)
          ||typeof b.decision_sha256!=='string'||!/^[a-f0-9]{64}$/.test(b.decision_sha256)) return null;
      wrappers.push(...rows.filter(row=>row?.role==='assistant'&&row.biggy_realtime?.transport==='physical_pedal'
        &&['pending','completed'].includes(row.biggy_realtime.state)&&row.biggy_realtime.turn_id===b.turn_id
        &&row.biggy_realtime.physical_press_id===p.pressId&&row.biggy_realtime.selection_epoch===p.selectionEpoch));
    }
    if (wrappers.length !== 1) return null;
    const meta = wrappers[0].biggy_realtime;
    const users = rows.filter(row => row?.role === 'user' && row.biggy_realtime?.transport === 'physical_pedal'
      && row.biggy_realtime.turn_id === meta.turn_id && row.biggy_realtime.physical_press_id === p.pressId
      && row.biggy_realtime.selection_epoch === p.selectionEpoch);
    if (users.length !== 1 || rows.indexOf(users[0]) >= rows.indexOf(wrappers[0])
        || rows.indexOf(wrappers[0]) >= rows.indexOf(finals[0])) return null;
    if ([...rows].reverse().find(row=>row?.role==='user') !== users[0]
        || [...rows].reverse().find(row=>row?.role==='assistant') !== finals[0]) return null;
    return [users[0],wrappers[0],finals[0]];
  }
  window.__biggyPhysicalHandoffPresentationCurrent = (sid,rid,rows) => !!physicalHandoffPresentationRows(sid,rid,rows);
  window.__biggyPresentApiVoiceTurn = function presentApiVoiceTurn(sid, turnId) {
    if (typeof sid !== 'string' || sid !== currentHermesSessionId()
        || typeof turnId !== 'string' || !/^[A-Za-z0-9_]{1,32}$/.test(turnId)) return false;
    if (typeof S === 'undefined' || !S || !S.session || S.session.session_id !== sid
        || S.session.profile !== 'biggy' || !Array.isArray(S.messages)) return false;
    let selected = S.messages.filter((row) => row && (row.biggy_realtime?.turn_id === turnId
      || row.biggy_native_request_id === turnId
      || (row.role === 'assistant' && row.voice_timing?.request_id === turnId)));
    const physicalHandoff = physicalHandoffPresentationRows(sid,turnId,S.messages);
    if (physicalHandoff) selected = physicalHandoff;
    else if (selected.length !== 2 || selected[0].role !== 'user' || selected[1].role !== 'assistant') return false;
    const realtimePair = selected.every((row) => row.biggy_realtime?.turn_id === turnId);
    const nativePair = selected.every((row) => row.biggy_native_request_id === turnId)
      && selected[1].voice_timing?.request_id === turnId
      && selected[1].tts_owner === 'api_realtime_austin';
    if (!physicalHandoff && !realtimePair && !nativePair) return false;
    if ([...S.messages].reverse().find((row) => row?.role === 'user') !== selected[0]
        || [...S.messages].reverse().find((row) => row?.role === 'assistant') !== selected.at(-1)) return false;
    const physical = coordinatedPhysicalPair(selected);
    if ((physical && isHomeDismissedTurn(selected, sid)) || regressesPhysicalPresentation(sid, selected)) return false;
    // Freshness is presentation identity here, not a wall-clock guess. Current
    // generated text can change while its persisted timestamp stays constant.
    liveTurn.begin(S.messages.filter((row) => !selected.includes(row)));
    completionMessages = selected.map((row) => ({ ...row, _current_turn: true }));
    completionMessagesSessionId = sid;
    if (physical) {
      if (serverTurnSession !== sid) { serverTurnSession = sid; serverTurnFloor = 0; }
      serverTurnFloor = Math.max(serverTurnFloor, Number(selected[0].timestamp || 0));
    }
    clearHomeDismissForOutgoingTurn(sid);
    window.__biggyBootHydrationPhase = false;
    const lane = ensureArgusConversationLane();
    if (lane) {
      delete lane.dataset.homeHidden;
      delete lane.dataset.historyView;
      delete lane.dataset.signature;
      lane.hidden = false;
    }
    renderArgusConversationLane();
    const answer = selected.at(-1);
    const presentedTurn = liveTurn.serial();
    if (lane && !lane.hidden && answer.biggy_realtime?.transport === 'physical_pedal') {
      requestAnimationFrame(() => requestAnimationFrame(() => {
        if (currentHermesSessionId() === sid && liveTurn.serial() === presentedTurn && !lane.hidden) {
          window.__biggyRoundTrip?.physicalPresented?.(sid, selected[0], answer);
        }
      }));
    }
    const owner=capturePhysicalDocumentCompletion(sid,answer,liveTurn.serial());
    if(owner)requestAnimationFrame(()=>requestAnimationFrame(()=>window.__biggyHandleDocumentResult(answer,owner)));
    if(lane)lane.dataset.documentPresentation = owner ? 'pending' : 'blocked_context';
    return true;
  };

  function installArgusConversationLane(mainChat) {
    const lane = ensureArgusConversationLane(mainChat);
    const revealForNewTurn = () => {
      if (!lane) return;
      const sid = currentHermesSessionId();
      clearHomeDismissForOutgoingTurn(sid);
      window.__biggyBootHydrationPhase = false;
      delete lane.dataset.homeHidden;
      delete lane.dataset.historyView;
      delete lane.dataset.signature;
      lane.hidden = false;
      liveTurn.begin(existingLiveTranscript());
      completionMessages = [];
    };
    const composer = document.getElementById('msg');
    const send = document.getElementById('btnSend');
    if (composer && composer.dataset.biggyConversationReveal !== '1') {
      composer.dataset.biggyConversationReveal = '1';
      composer.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.shiftKey) revealForNewTurn();
      });
    }
    if (send && send.dataset.biggyConversationReveal !== '1') {
      send.dataset.biggyConversationReveal = '1';
      send.addEventListener('click', revealForNewTurn);
    }
    syncArgusConversationLaneBoundary(lane, mainChat);
    renderArgusConversationLane();
    if (conversationLaneTimer) clearInterval(conversationLaneTimer);
    // Hermes owns the live transcript. This is merely a low-frequency safety
    // reconciliation for alternate clients/PTT, deliberately not a 500 ms
    // render loop competing with the galaxy on a tablet.
    conversationLaneTimer = setInterval(() => {
      if (conversationLaneRenderQueued) return;
      conversationLaneRenderQueued = true;
      requestAnimationFrame(() => {
        conversationLaneRenderQueued = false;
        renderArgusConversationLane();
      });
    }, 2500);
  }

  function ensureArgusIngestDialog(mainChat) {
    const host = mainChat || document.getElementById('mainChat');
    if (!host) return null;
    let dialog = host.querySelector('#biggyArgusIngestDialog');
    if (dialog) return dialog;
    dialog = el('section', 'biggy-argus-ingest-dialog');
    dialog.id = 'biggyArgusIngestDialog';
    dialog.style.zIndex = 'calc(var(--biggy-layer-reactor, 10) + 2)';
    dialog.dataset.biggyLayer = 'workspace';
    dialog.hidden = true;
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'false');
    dialog.setAttribute('aria-label', 'ARGUS ingestion exception');
    host.appendChild(dialog);
    return dialog;
  }

  function closeArgusIngestDialog() {
    const dialog = document.getElementById('biggyArgusIngestDialog');
    if (dialog) dialog.hidden = true;
  }

  function argusLocalIngestJobStatus(item, expected) {
    const job = item?.job;
    if (!item || item.source !== expected.source || item.source_hash !== expected.sourceHash
        || !job || job.id !== expected.jobId || job.source !== expected.source
        || job.hash !== expected.sourceHash) {
      return {terminal: true, text: 'Ingestion result identity changed. Close and reopen this source to reconcile; nothing was retried.'};
    }
    const state = job.state;
    if (state === 'QUEUED') return {terminal: false, text: 'Local re-ingestion queued · ' + job.id + '. No completion is claimed.'};
    if (state === 'RUNNING') return {terminal: false, text: 'Local re-ingestion job: RUNNING (saved state) · ' + job.id + '. Completion is pending; process liveness is not verified here.'};
    if (state === 'READY') {
      let receipt = job.result;
      try { if (typeof receipt === 'string') receipt = JSON.parse(receipt); } catch (_) { receipt = null; }
      if (!receipt || receipt.state !== 'READY' || receipt.source !== expected.source
          || !/^[a-f0-9]{32}$/.test(receipt.active_generation || '') || receipt.canary?.passed !== true) {
        return {terminal: true, text: 'Local ingestion returned READY without a qualified terminal receipt. Reopen this source to reconcile; no success is claimed.'};
      }
      return {terminal: true, text: 'Local re-ingestion completed · generation ' + receipt.active_generation
        + '. Retrieval canary passed. Source-content answer verification remains separate.'};
    }
    if (['FAILED', 'BLOCKED', 'NEEDS_REVIEW', 'UNCERTAIN'].includes(state)) {
      let receipt = job.result;
      try { if (typeof receipt === 'string') receipt = JSON.parse(receipt); } catch (_) { receipt = null; }
      const preserved = receipt?.state === state && receipt.source === expected.source
        && receipt.old_index_preserved === true;
      return {terminal: true, text: 'Local re-ingestion ' + state + ' · ' + job.id
        + (preserved ? '. Prior index preservation confirmed by the saved receipt. ' : '. ')
        + 'See the saved outcome evidence; no automatic retry.'};
    }
    return {terminal: true, text: 'Local ingestion job state unavailable. Close and reopen to reconcile; no automatic retry.'};
  }

  async function followArgusLocalIngestJob(dialog, token, request, expected, result, initial) {
    const deadline = Date.now() + 630000;
    let item = initial;
    const current = () => dialog.dataset.request === token && !dialog.hidden && result.isConnected !== false;
    while (current()) {
      const view = argusLocalIngestJobStatus(item, expected);
      result.textContent = view.text;
      if (view.terminal) { invalidateArgusPaneSource(expected.source); pollRagWorldState().catch(() => {}); return; }
      if (Date.now() >= deadline) {
        result.textContent = 'Local ingestion is still unconfirmed. Reopen this source for the saved outcome; no automatic retry.';
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 2000));
      if (!current()) return;
      try {
        item = (await request({source: expected.source, action: 'problem-inspect'})).current;
      } catch (_) {
        if (current()) result.textContent = 'Local ingestion status unavailable. The submitted job was not retried. Reopen this source to reconcile.';
        return;
      }
      if (!current()) return;
    }
  }

  async function openArgusIngestDialog(row) {
    const dialog = ensureArgusIngestDialog();
    if (!dialog || !row) return;
    const source = String(row.source || '');
    const file = String(row.file || source.split('/').pop() || 'unknown file');
    const token = crypto.randomUUID();
    dialog.dataset.source = source;
    dialog.dataset.request = token;
    dialog.hidden = false;
    dialog.innerHTML = `<strong>${esc(file)}</strong><small>${esc(source)}</small><p>Checking the current source and saved decisions…</p><div class="biggy-argus-ingest-dialog-actions"><button type="button" data-problem-close>CLOSE</button></div>`;
    const wireClose = () => dialog.querySelector('[data-problem-close]')?.addEventListener('click', closeArgusIngestDialog);
    wireClose();
    const request = async (body) => {
      const response = await fetch(V6_WORLD_DISPOSITION_PATH, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      const value = await response.json().catch(() => ({}));
      if (!response.ok || !value.ok) throw new Error(value.error || 'RAG action unavailable');
      return value;
    };
    let item;
    try { item = (await request({source,action:'problem-inspect'})).current; }
    catch (error) {
      if (dialog.dataset.request !== token) return;
      dialog.querySelector('p').textContent = `Unable to inspect this source: ${String(error.message || error)}`;
      return;
    }
    if (dialog.dataset.request !== token || dialog.hidden) return;
    const held = item.held === true;
    const deferred = item.disposition === 'deferred';
    const job = item.job;
    const inFlight = job && ['QUEUED','RUNNING','UNCERTAIN'].includes(job.state);
    dialog.innerHTML = '<div class="biggy-argus-ingest-dialog-kicker">LIBRARY // SOURCE DECISION</div>'
      + `<strong>${esc(file)}</strong><small>${esc(source)}</small>`
      + `<p>${esc(item.reason || row.reason || 'Review the current source before acting.')}</p>`
      + `<p>${held ? 'OWNER REVIEW HELD · ' + esc(item.hold_reason || 'The existing review workflow controls this hold.') : deferred ? 'DEFERRED · original source and index retained.' : esc(formatArgusIngestPhase(item))}</p>`
      + (job ? `<p>Last re-ingestion: ${esc(job.state)}${job.ended ? ' · ' + esc(new Date(job.ended * 1000).toISOString()) : ''}</p>` : '')
      + (!item.available ? '<p>Original is currently missing or inaccessible. Re-ingestion is unavailable.</p>' : '')
      + (item.retry_allowed === true && !inFlight ? '<p>Local re-ingestion is eligible for this exact source version. RE-INGEST submits one source-bound job; it does not assign an AI worker.</p>' : '')
      + '<p>Defer removes this version from the active radar. It preserves the file, index and review evidence. It does not approve extraction quality.</p>'
      + '<div class="biggy-argus-ingest-dialog-actions">'
      + (item.available ? '<button type="button" data-problem-source>OPEN SOURCE</button>' : '')
      + (!held && item.problem && item.source_hash && !inFlight ? `<button type="button" data-problem-action="${deferred ? 'restore' : 'defer'}">${deferred ? 'RETURN TO RADAR' : 'DEFER'}</button>` : '')
      + (item.retry_allowed === true && !inFlight ? '<button type="button" data-problem-action="retry">RE-INGEST</button>' : '')
      + '<button type="button" data-problem-close>CLOSE</button></div><p data-problem-result role="status"></p>';
    wireClose();
    dialog.querySelector('[data-problem-source]')?.addEventListener('click', () => openGalaxyFilterDocument(source));
    dialog.querySelectorAll('[data-problem-action]').forEach(button => {
      const operationId = crypto.randomUUID();
      button.addEventListener('click', async () => {
        const action = button.dataset.problemAction;
        dialog.querySelectorAll('[data-problem-action]').forEach(control => { control.disabled = true; });
        const result = dialog.querySelector('[data-problem-result]');
        result.textContent = 'Saving this source-bound action…';
        try {
          const receipt = await request({source,action:'problem-' + action,source_hash:item.source_hash,expected_revision:item.revision,operation_id:operationId});
          invalidateArgusPaneSource(source, receipt);
          if (dialog.dataset.request !== token) return;
          const saved = (await request({source,action:'problem-inspect'})).current;
          if (dialog.dataset.request !== token) return;
          const matched = action === 'retry' ? saved.job?.id === receipt.job_id : saved.revision === receipt.revision && saved.disposition === receipt.disposition;
          if (!matched) throw new Error('Saved result is not yet qualified; inspect before retrying.');
          if (action === 'retry') {
            await followArgusLocalIngestJob(dialog, token, request,
              {source, sourceHash: item.source_hash, jobId: receipt.job_id}, result, saved);
          } else {
            result.textContent = `${action === 'defer' ? 'Deferred' : 'Returned to radar'} · saved revision ${receipt.revision}. Original and index preserved.`;
          }
          pollRagWorldState().catch(() => {});
        } catch (error) {
          if (dialog.dataset.request === token) result.textContent = `Action not confirmed: ${String(error.message || error)} Close and reopen to reconcile the saved result before retrying.`;
        }
      }, {once:true});
    });
  }

  async function openArgusProblemInventory() {
    const dialog = ensureArgusIngestDialog();
    if (!dialog) return;
    const token = crypto.randomUUID();
    dialog.dataset.request = token;
    dialog.hidden = false;
    dialog.innerHTML = '<strong>LIBRARY PROBLEM FILES</strong><p>Loading current source-bound inventory…</p><div class="biggy-argus-ingest-dialog-actions"><button type="button" data-problem-close>CLOSE</button></div>';
    dialog.querySelector('[data-problem-close]').addEventListener('click', closeArgusIngestDialog);
    try {
      const response = await fetch(V6_WORLD_STATUS_PATH, {cache:'no-store'});
      const data = await response.json();
      if (!response.ok || !data.ledger_available) throw new Error('Current Library inventory unavailable');
      if (dialog.dataset.request !== token || dialog.hidden) return;
      const rows = (Array.isArray(data.recent) ? data.recent : []).filter(row => ['issue','parked','deferred','ingesting'].includes(row.state));
      const active = rows.filter(row => row.state === 'issue').length;
      const deferred = rows.filter(row => row.state === 'deferred').length;
      const held = rows.filter(row => row.state === 'parked').length;
      dialog.innerHTML = '<div class="biggy-argus-ingest-dialog-kicker">LIBRARY // PROBLEM FILES</div>'
        + `<strong>${active} active · ${deferred} deferred · ${held} parked</strong><p>${rows.length} returned sources. Saved deferrals and owner holds preserve the source and quality warnings. Select a source for its current state and available actions.</p>`
        + `<select data-problem-select aria-label="Problem source" style="width:100%;max-width:100%">${rows.map((row,index) => `<option value="${index}">${esc(row.file || row.source)} · ${esc(row.state)} · ${esc(row.source)}</option>`).join('')}</select>`
        + '<div class="biggy-argus-ingest-dialog-actions"><button type="button" data-problem-review>REVIEW SELECTED</button><button type="button" data-problem-close>CLOSE</button></div>';
      dialog.querySelector('[data-problem-close]').addEventListener('click', closeArgusIngestDialog);
      dialog.querySelector('[data-problem-review]').addEventListener('click', () => {
        const row = rows[Number(dialog.querySelector('[data-problem-select]').value)];
        if (row) openArgusIngestDialog(row);
      });
    } catch (error) {
      if (dialog.dataset.request === token) dialog.querySelector('p').textContent = String(error.message || error);
    }
  }

  async function argusRagIngestJson(path, options = {}) {
    const url = `${ARGUS_RAG_INGEST_PROXY}${path}`;
    if (typeof window.api === 'function') return window.api(url, options);
    const response = await fetch(url, { ...options, cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}: ${(await response.text()).slice(0, 240)}`);
    return response.json();
  }

  function selectedArgusLibraryFolder(panel) {
    if (!panel) return '';
    return [
      panel.querySelector('#biggyArgusLibraryFolder'),
      panel.querySelector('#biggyArgusLibrarySubfolder'),
      panel.querySelector('#biggyArgusLibraryLevel3'),
      panel.querySelector('#biggyArgusLibraryLevel4'),
    ].map((select) => String(select && select.value || '').trim()).filter(Boolean).join('/');
  }

  function heartbeatAgeSeconds(value) {
    const numeric = Number(value);
    const parsed = Number.isFinite(numeric) && numeric > 0 ? numeric * 1000 : Date.parse(String(value || ''));
    const age = (Date.now() - parsed) / 1000;
    return Number.isFinite(age) && age >= 0 ? Math.max(0, age) : Infinity;
  }

  function ensureArgusRagIngestTools(hud) {
    if (!hud) return null;
    let panel = hud.querySelector('#biggyArgusIngestTools');
    if (panel) return panel;
    panel = el('section', 'biggy-argus-ingest-tools');
    panel.id = 'biggyArgusIngestTools';
    panel.setAttribute('aria-label', 'ARGUS RAG ingestion tools');
    panel.innerHTML = '<div class="biggy-argus-ingest-heading"><span>RAG INGEST TOOLS</span>'
      + '<button id="biggyArgusRefreshFolders" type="button" title="Refresh library folders" aria-label="Refresh library folders">↺</button></div>'
      + '<div class="biggy-argus-ingest-kicker">DROP TO LIBRARY FOLDER // WATCHER INDEXES</div>'
      + '<div class="biggy-argus-ingest-folder-grid">'
      + '<label>FOLDER<select id="biggyArgusLibraryFolder"><option value="">LOADING…</option></select></label>'
      + '<label>SUBFOLDER<select id="biggyArgusLibrarySubfolder" disabled><option value="">SELECT FOLDER FIRST</option></select></label>'
      + '<label>LEVEL 3<select id="biggyArgusLibraryLevel3" disabled><option value="">SELECT SUBFOLDER FIRST</option></select></label>'
      + '<label>LEVEL 4<select id="biggyArgusLibraryLevel4" disabled><option value="">SELECT LEVEL 3 FIRST</option></select></label></div>'
      + '<label class="biggy-argus-ingest-drop" tabindex="0">DROP FILE TO INGEST<input id="biggyArgusIngestFile" type="file" hidden></label>'
      + '<div id="biggyArgusIngestUploadStatus" class="biggy-argus-ingest-note" aria-live="polite"></div>'
      + '<div class="biggy-argus-ingest-block"><div class="biggy-argus-ingest-label">INGEST STATUS <span id="biggyArgusWatcherDot">●</span></div>'
      + '<div id="biggyArgusIngestJobs" class="biggy-argus-ingest-job">● <span>WAITING FOR WATCHER EVENT</span></div>'
      + '<div id="biggyArgusIngestIdentity" class="biggy-argus-ingest-note"></div><div class="biggy-argus-ingest-heartbeat"><i></i></div>'
      + '<div id="biggyArgusIngestQueue" class="biggy-argus-ingest-queue"><div class="biggy-argus-ingest-empty">NO INGEST EVENTS YET</div></div>'
      + '<div id="biggyArgusQuarantine" class="biggy-argus-ingest-note"></div></div>'
      + '<div class="biggy-argus-ingest-block"><div class="biggy-argus-ingest-label">NEW LIBRARY FOLDER</div>'
      + '<div id="biggyArgusNewFolderParent" class="biggy-argus-ingest-kicker">CREATE A TOP-LEVEL LIBRARY FOLDER</div>'
      + '<div class="biggy-argus-new-folder"><input id="biggyArgusNewFolderName" type="text" placeholder="FOLDER NAME" autocomplete="off">'
      + '<button id="biggyArgusCreateFolder" type="button" aria-label="Create library folder">+</button></div>'
      + '<div id="biggyArgusFolderStatus" class="biggy-argus-ingest-note" aria-live="polite"></div></div>'
      + '<div class="biggy-argus-ingest-footer-grid"><div><span>CORPUS STATUS</span><b id="biggyArgusCorpusVectors">—</b><small id="biggyArgusCorpusCollection"></small></div>'
      + '<div><span>LOW-LATENCY PATH</span><b class="biggy-argus-ingest-flow">EMBED → QDRANT → ARGUS</b><small>ONE VERIFIED PATH WITH MEMORY AND CONTINUITY</small></div></div>';
    hud.appendChild(panel);

    const folder = panel.querySelector('#biggyArgusLibraryFolder');
    const subfolder = panel.querySelector('#biggyArgusLibrarySubfolder');
    const level3 = panel.querySelector('#biggyArgusLibraryLevel3');
    const level4 = panel.querySelector('#biggyArgusLibraryLevel4');
    const upload = panel.querySelector('#biggyArgusIngestFile');
    const drop = panel.querySelector('.biggy-argus-ingest-drop');
    const uploadStatus = panel.querySelector('#biggyArgusIngestUploadStatus');

    const setOptions = (select, names, rootLabel) => {
      select.innerHTML = '';
      if (rootLabel) {
        const root = el('option');
        root.value = '';
        root.textContent = `${rootLabel.toUpperCase()} (ROOT)`;
        select.appendChild(root);
      }
      names.forEach((name) => {
        const option = el('option');
        option.value = String(name);
        option.textContent = String(name).toUpperCase();
        select.appendChild(option);
      });
    };
    const setUnavailable = (select, text) => {
      select.innerHTML = '';
      const option = el('option');
      option.value = '';
      option.textContent = text;
      select.appendChild(option);
      select.disabled = true;
    };
    const refreshNewFolderParent = () => {
      const parent = selectedArgusLibraryFolder(panel);
      panel.querySelector('#biggyArgusNewFolderParent').textContent = parent
        ? `CREATE IN ${parent.toUpperCase()}` : 'CREATE A TOP-LEVEL LIBRARY FOLDER';
    };
    const fillArgusChildFolders = async (select, parent, emptyLabel, priorValue = '') => {
      if (!parent) {
        setUnavailable(select, emptyLabel);
        return;
      }
      setUnavailable(select, 'LOADING…');
      try {
        const data = await argusRagIngestJson(`/library-folders?parent=${encodeURIComponent(parent)}`);
        setOptions(select, Array.isArray(data.folders) ? data.folders : [], parent);
        select.disabled = false;
        if (priorValue && Array.from(select.options).some((option) => option.value === priorValue)) select.value = priorValue;
      } catch (_) {
        setUnavailable(select, 'FOLDER API OFFLINE');
      }
    };
    const refreshArgusLibraryLevel4 = async (priorValue = '') => {
      const parent = folder.value && subfolder.value && level3.value
        ? `${folder.value}/${subfolder.value}/${level3.value}` : '';
      await fillArgusChildFolders(level4, parent, 'SELECT LEVEL 3 FIRST', priorValue);
      refreshNewFolderParent();
    };
    const refreshArgusLibraryLevel3 = async (priorLevel3 = '', priorLevel4 = '') => {
      const parent = folder.value && subfolder.value ? `${folder.value}/${subfolder.value}` : '';
      await fillArgusChildFolders(level3, parent, 'SELECT SUBFOLDER FIRST', priorLevel3);
      await refreshArgusLibraryLevel4(priorLevel4);
    };
    const refreshArgusLibrarySubfolders = async (priorSubfolder = '', priorLevel3 = '', priorLevel4 = '') => {
      await fillArgusChildFolders(subfolder, folder.value, 'SELECT FOLDER FIRST', priorSubfolder);
      await refreshArgusLibraryLevel3(priorLevel3, priorLevel4);
    };
    const refreshArgusLibraryFolders = async () => {
      const previous = [folder.value, subfolder.value, level3.value, level4.value];
      setUnavailable(folder, 'LOADING…');
      try {
        const data = await argusRagIngestJson('/library-folders');
        const names = Array.isArray(data.folders) ? data.folders : [];
        setOptions(folder, names, '');
        folder.disabled = false;
        if (!names.length) setUnavailable(folder, 'NO FOLDERS FOUND');
        else if (previous[0] && names.includes(previous[0])) folder.value = previous[0];
        await refreshArgusLibrarySubfolders(previous[1], previous[2], previous[3]);
        panel.dataset.foldersLoaded = '1';
      } catch (_) {
        setUnavailable(folder, 'FOLDER API OFFLINE');
        setUnavailable(subfolder, 'SUBFOLDER API OFFLINE');
        setUnavailable(level3, 'SELECT SUBFOLDER FIRST');
        setUnavailable(level4, 'SELECT LEVEL 3 FIRST');
      }
      refreshNewFolderParent();
    };

    const renderQueue = (status) => {
      const box = panel.querySelector('#biggyArgusIngestQueue');
      if (!status || !Array.isArray(status.queue)) {
        box.innerHTML = '<div class="biggy-argus-ingest-empty">WATCHER FEED UNAVAILABLE · Library radar retains its separate source records.</div>';
        return;
      }
      const pane = currentArgusPaneProjection(undefined, status);
      if (!pane?.complete) {
        box.innerHTML = '<div class="biggy-argus-ingest-empty">Library status check incomplete.</div>';
        return;
      }
      const rows = argusPaneWatcherRows(status, pane).filter((row) => ['failed', 'quarantined', 'needs_review'].includes(String(row && row.phase || '').toLowerCase()));
      if (!rows.length) {
        box.innerHTML = '<div class="biggy-argus-ingest-empty">No actionable rows in this bounded feed.</div>';
        return;
      }
      box.innerHTML = '<div class="biggy-argus-ingest-empty">WATCHER FEED · SHOWING ' + Math.min(rows.length, 8) + ' OF ' + rows.length + ' VISIBLE HISTORY ROWS</div>' + rows.slice(0, 8).map((row) => {
        const phaseName = String(row && row.phase || 'issue').toLowerCase();
        const resolved = row && row.acceptance_bound === true;
        const displayPhase = resolved && row.watcher_display ? String(row.watcher_display) : (phaseName === 'needs_review' ? 'QUALITY REVIEW REQUIRED' : phaseName.toUpperCase());
        const rowClass = resolved ? 'resolved' : phaseName;
        const source = String(row.source || row.path || '');
        const file = String(row.basename || source.replace(/\\/g, '/').split('/').pop() || row.pub_id || 'Unknown file');
        const reason = row.reason ? `<small>${esc(row.reason)}</small>` : '';
        const detail = encodeURIComponent(JSON.stringify({file, source, phase:phaseName, reason:row.reason || 'Attention required', quality_state:row.quality_state || '', acceptance_bound: !!resolved, watcher_display: row.watcher_display || ''}));
        // Only the strict served-acceptance boolean distinguishes resolved
        // history; a producer label or retained failure phase cannot do so.
        const historyStyle = resolved ? ' style="border-color:rgba(96,173,139,.42);background:rgba(21,48,39,.3);color:#b2c9bd"' : '';
        return `<div class="biggy-argus-ingest-queue-row is-${esc(rowClass)}"${historyStyle}><b>${esc(file)}</b>`
          + `<span>${esc(displayPhase)} · ${esc(row.folder || source)}</span>${reason}<small>Retained record updated ${esc(row.updated_at || 'clock unavailable')}</small>`
          + `<button type="button" data-argus-ingest-review="${detail}">SOURCE &amp; ACTIONS</button></div>`;
      }).join('');
      // Every entry uses the same current-source/hash/revision and saved-receipt gate.
      // A watcher row alone is never permission to replay ingestion or release a hold.
      box.querySelectorAll('[data-argus-ingest-review]').forEach((button) => button.addEventListener('click', () => {
        try { openArgusIngestDialog(JSON.parse(decodeURIComponent(button.dataset.argusIngestReview))); } catch (_) {}
      }));
    };

    panel.__renderStatus = (health, status) => {
      const count = health && (health.vector_count ?? health.vectors ?? health.qdrant_vectors);
      // 2026-11-26 ARGUS RAG 2: the corpus is the old store plus the new one; show the total and name both.
      const rag2Count = health && Number.isFinite(Number(health.rag2_vector_count)) ? Number(health.rag2_vector_count) : null;
      const total = rag2Count !== null && Number.isFinite(Number(count)) ? Number(count) + rag2Count : count;
      panel.querySelector('#biggyArgusCorpusVectors').textContent = `${total ?? '—'} VECTORS`;
      panel.querySelector('#biggyArgusCorpusCollection').textContent = String(health && (health.collection || health.qdrant_collection) || 'argus_kb')
        + (rag2Count !== null ? ` + ${String(health.rag2_collection || 'argus_rag2')}` : '');
      const stale = !status || heartbeatAgeSeconds(status.heartbeat) > 90;
      if (argusPaneProjection && argusPaneProjection.watcherKey !== argusPaneWatcherKey(status)) {
        argusPaneProjection = null;
        renderArgusRagOverview(lastGoodRagWorldStatus);
      }
      const pane = currentArgusPaneProjection(undefined, status);
      const active = !!(pane?.activeJobs || status && (status.status === 'active' || status.indicator_state === 'ACTIVE'
        || /^(detected|queued|indexing|extracting|embedding|active)$/i.test(status.current_phase || '')));
      const retainedSource = argusPaneSource(status?.last_file);
      const knownLastSource = retainedSource.includes('/') ? retainedSource
        : pane?.monitorSource?.endsWith('/' + retainedSource) ? pane.monitorSource : '';
      const heldLastFailure = pane?.complete && pane.qualified.get(knownLastSource)?.aside === true;
      const failure = !!(status && (status.status === 'error' || /^(failed|quarantined)$/i.test(status.current_phase || ''))) && !heldLastFailure;
      const alarm = stale || active || failure || !pane?.complete || pane.attention > 0;
      const phaseName = pane?.activeJobs && !/^(detected|queued|indexing|extracting|embedding|active)$/i.test(status?.current_phase || '') ? 'SAVED INGEST JOB PENDING' : String(status && (status.current_phase || status.indicator_state || status.status) || (stale ? 'WATCHER UNREACHABLE' : 'RUNNING'));
      const file = String(status && status.last_file || '');
      const reason = String(status && status.last_error || '');
      const job = panel.querySelector('#biggyArgusIngestJobs');
      job.className = `biggy-argus-ingest-job ${alarm ? 'is-active' : 'is-ready'}`;
      const idle = !stale && !active && !failure;
      job.innerHTML = !pane?.complete ? '● <span>Library status check incomplete.</span>'
        : idle && pane.attention === 0 ? '● <span>Library ready</span>'
          : idle ? '● <span>Library attention required</span>'
            : `● <span>${esc(phaseName.toUpperCase())}${file && !heldLastFailure && !pane?.activeJobs ? ` · ${esc(file)}` : ''}</span>`;
      panel.querySelector('#biggyArgusWatcherDot').className = alarm ? 'is-active' : 'is-ready';
      const identity = panel.querySelector('#biggyArgusIngestIdentity');
      identity.textContent = !idle && !heldLastFailure ? reason : '';
      // Raw historical quarantine totals remain canonical; they are not the
      // actionable count for this pane and must not reintroduce set-aside items.
      panel.querySelector('#biggyArgusQuarantine').textContent = '';
      renderQueue(status);
      return active ? 1000 : 4000;
    };
    panel.__setStatusError = (error) => {
      panel.querySelector('#biggyArgusCorpusVectors').textContent = 'CORPUS HEALTH UNAVAILABLE';
      const job = panel.querySelector('#biggyArgusIngestJobs');
      job.className = 'biggy-argus-ingest-job is-active';
      job.innerHTML = '<span>● STATUS PATH UNAVAILABLE</span>';
      panel.querySelector('#biggyArgusIngestIdentity').textContent = String(error && error.message || error || '');
    };
    panel.__refreshFolders = refreshArgusLibraryFolders;

    folder.addEventListener('change', async () => { await refreshArgusLibrarySubfolders(); refreshNewFolderParent(); });
    subfolder.addEventListener('change', async () => { await refreshArgusLibraryLevel3(); refreshNewFolderParent(); });
    level3.addEventListener('change', async () => { await refreshArgusLibraryLevel4(); refreshNewFolderParent(); });
    level4.addEventListener('change', refreshNewFolderParent);
    panel.querySelector('#biggyArgusRefreshFolders').addEventListener('click', () => refreshArgusLibraryFolders());

    const queueUpload = async (file) => {
      if (!file) return;
      const destination = selectedArgusLibraryFolder(panel);
      if (!destination) {
        uploadStatus.textContent = 'SELECT A RAG LIBRARY FOLDER FIRST';
        return;
      }
      const body = new FormData();
      body.append('file', file);
      uploadStatus.textContent = `UPLOADING ${file.name} → ${destination}…`;
      try {
        const response = await fetch(`${ARGUS_RAG_INGEST_PROXY}/ingest-upload?folder=${encodeURIComponent(destination)}`, { method: 'POST', body });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const payload = await response.json().catch(() => ({}));
        uploadStatus.textContent = `QUEUED ${payload.filename || file.name} IN ${payload.destination || `LIBRARY/${destination}`}`;
      } catch (error) {
        uploadStatus.textContent = `INGEST UPLOAD FAILED // ${String(error.message || error)}`;
      }
      upload.value = '';
      refreshArgusRagIngestStatus().catch(() => {});
    };
    upload.addEventListener('change', () => queueUpload(upload.files && upload.files[0]));
    drop.addEventListener('dragover', (event) => { event.preventDefault(); drop.classList.add('is-dragging'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('is-dragging'));
    drop.addEventListener('drop', (event) => {
      event.preventDefault();
      drop.classList.remove('is-dragging');
      queueUpload(event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0]);
    });
    drop.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); upload.click(); }
    });

    const createFolder = async () => {
      const input = panel.querySelector('#biggyArgusNewFolderName');
      const status = panel.querySelector('#biggyArgusFolderStatus');
      const leaf = input.value.trim();
      if (!leaf) return;
      if (leaf === '.' || leaf === '..' || /[/\\]/.test(leaf)) {
        status.textContent = 'USE A SINGLE FOLDER NAME WITHOUT SLASHES';
        return;
      }
      const parent = selectedArgusLibraryFolder(panel);
      const name = [parent, leaf].filter(Boolean).join('/');
      try {
        await argusRagIngestJson('/library-folders', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }),
        });
        status.textContent = `CREATED ${name}`;
        input.value = '';
        await refreshArgusLibraryFolders();
      } catch (error) {
        status.textContent = `CREATE FAILED // ${String(error.message || error)}`;
      }
    };
    panel.querySelector('#biggyArgusCreateFolder').addEventListener('click', createFolder);
    panel.querySelector('#biggyArgusNewFolderName').addEventListener('keydown', (event) => {
      if (event.key === 'Enter') { event.preventDefault(); createFolder(); }
    });
    refreshNewFolderParent();
    return panel;
  }

  function scheduleArgusRagIngestStatus(delay = 4000) {
    stopArgusRagIngestPolling();
    const hud = document.getElementById('biggyArgusRagOverview');
    if (!hud || hud.hidden) return;
    ragIngestPollTimer = setTimeout(() => refreshArgusRagIngestStatus().catch(() => {}), delay);
  }

  async function refreshArgusRagIngestStatus() {
    if (ragIngestStatusInFlight) return;
    const hud = document.getElementById('biggyArgusRagOverview');
    if (!hud || hud.hidden) return;
    const panel = ensureArgusRagIngestTools(hud);
    ragIngestStatusInFlight = true;
    let nextDelay = 5000;
    try {
      const [health, status] = await Promise.all([
        argusRagIngestJson('/health'),
        argusRagIngestJson('/ingest-status').catch(() => null),
      ]);
      nextDelay = panel.__renderStatus(health, status);
    } catch (error) {
      panel.__setStatusError(error);
    } finally {
      ragIngestStatusInFlight = false;
      scheduleArgusRagIngestStatus(nextDelay);
    }
  }

  function refreshArgusRagIngestTools(options = {}) {
    const hud = document.getElementById('biggyArgusRagOverview');
    if (!hud) return;
    const panel = ensureArgusRagIngestTools(hud);
    if (options.folders || panel.dataset.foldersLoaded !== '1') panel.__refreshFolders().catch(() => {});
    refreshArgusRagIngestStatus().catch(() => {});
  }

  function startArgusRagIngestPolling() {
    stopArgusRagIngestPolling();
    refreshArgusRagIngestTools();
  }

  function stopArgusRagIngestPolling() {
    if (ragIngestPollTimer !== null) clearTimeout(ragIngestPollTimer);
    ragIngestPollTimer = null;
  }

  let argusPaneProjection = null;
  let argusPaneProjectionPending = null;
  let argusPaneExpiryTimer = null;
  const argusPaneInspectionCache = new Map();
  let argusPaneEpoch = 0;
  const argusPaneDecisionBarriers = new Map();
  const argusPaneInspectionPending = new Map();
  const argusPaneInspectionQueue = [];
  let argusPaneInspectionActive = 0;
  function invalidateArgusPaneSource(source, receipt) {
    argusPaneDecisionBarriers.set(argusPaneSource(source), receipt || {forceInspection: true});
    argusPaneInspectionCache.delete(argusPaneSource(source));
    argusPaneEpoch += 1;
    argusPaneProjection = null;
    clearTimeout(argusPaneExpiryTimer);
    const hud = typeof document !== 'undefined' && document.getElementById('biggyArgusRagOverview');
    if (hud && !hud.hidden) renderArgusRagOverview(lastGoodRagWorldStatus);
  }
  function argusPaneInventoryKey(data, watcher) {
    return JSON.stringify([data?.attention_count, data?.recent, data?.registry_coverage_gaps,
      data?.ledger_available, data?.ledger_partial, argusPaneWatcherKey(watcher)]);
  }
  function refreshCachedArgusPaneInspection(source) {
    if (argusPaneInspectionPending.has(source)) return argusPaneInspectionPending.get(source);
    const epoch = argusPaneEpoch;
    let resolve, reject;
    const pending = new Promise((yes, no) => { resolve = yes; reject = no; });
    argusPaneInspectionPending.set(source, pending);
    const pump = () => {
      while (argusPaneInspectionActive < 2 && argusPaneInspectionQueue.length) {
        argusPaneInspectionActive += 1;
        void argusPaneInspectionQueue.shift()();
      }
    };
    argusPaneInspectionQueue.push(async () => {
      try {
        if (epoch !== argusPaneEpoch) throw new Error('Source decision changed before inspection');
        const inspectedAt = Date.now(), current = await inspectArgusPaneSource(source);
        if (epoch !== argusPaneEpoch) throw new Error('Source decision changed during inspection');
        if (current.source !== source || !/^[a-f0-9]{64}$/.test(current.source_hash || '')
            || typeof current.problem !== 'boolean' || typeof current.held !== 'boolean') {
          throw new Error('Source identity unavailable');
        }
        const saved = {current, inspectedAt};
        // Was: empty the whole cache at 128, which forced every source to be inspected again. Drop the oldest instead.
        while (argusPaneInspectionCache.size >= 2048) argusPaneInspectionCache.delete(argusPaneInspectionCache.keys().next().value);
        argusPaneInspectionCache.set(source, saved);
        resolve(saved);
      } catch (error) { reject(error); }
      finally {
        argusPaneInspectionPending.delete(source);
        argusPaneInspectionActive -= 1;
        pump();
      }
    });
    pump();
    return pending;
  }
  let argusPanePrimePending = null;
  const argusPaneInspectionFailed = new Map();   // source -> when the batch last could not inspect it
  function primeArgusPaneInspections(sources) {
    // Fresh for 60 s (unchanged hard expiry); renewed in one request once an entry is 40 s old.
    const stale = sources.filter(source => { const saved = argusPaneInspectionCache.get(source), failed = argusPaneInspectionFailed.get(source);
      return failed ? Date.now() - failed >= 40000 : (!saved || Date.now() - saved.inspectedAt >= 40000); });
    if (!stale.length) return Promise.resolve();
    if (argusPanePrimePending) return argusPanePrimePending;
    const epoch = argusPaneEpoch;
    argusPanePrimePending = (async () => {
      try {
        // The server takes request bodies up to 4096 bytes, so the list goes in a few parts (about 25 files each).
        const parts = [[]]; let bytes = 0;
        for (const source of stale) {
          const size = new TextEncoder().encode(JSON.stringify(source)).length + 1;
          if (bytes + size > 3400 && parts[parts.length - 1].length) { parts.push([]); bytes = 0; }
          parts[parts.length - 1].push(source); bytes += size;
        }
        let nextPart = 0;
        const runParts = async () => {
          while (nextPart < parts.length) {
            const part = parts[nextPart++];
            const one = new AbortController(), partTimer = setTimeout(() => one.abort(), 30000);
            try {
              const response = await fetch(V6_WORLD_DISPOSITION_PATH, {method: 'POST', headers: {'Content-Type': 'application/json'},
                credentials: 'same-origin', redirect: 'error', cache: 'no-store', signal: one.signal,
                body: JSON.stringify({action: 'problem-inspect-many', sources: part})});
              const value = await response.json();
              if (!response.ok || value.ok !== true || !value.items || epoch !== argusPaneEpoch) continue;
              const inspectedAt = Date.now();
              for (const source of part) {
                const current = value.items[source];
                if (!current || current.source !== source || !/^[a-f0-9]{64}$/.test(current.source_hash || '')
                    || typeof current.problem !== 'boolean' || typeof current.held !== 'boolean') { argusPaneInspectionCache.delete(source); argusPaneInspectionFailed.set(source, inspectedAt); continue; }
                argusPaneInspectionFailed.delete(source);
                while (argusPaneInspectionCache.size >= 2048) argusPaneInspectionCache.delete(argusPaneInspectionCache.keys().next().value);
                argusPaneInspectionCache.delete(source); argusPaneInspectionCache.set(source, {current, inspectedAt});
              }
            } catch (_) { /* this part is renewed by the next batch */ }
            finally { clearTimeout(partTimer); }
          }
        };
        await Promise.all([runParts(), runParts()]);
      } finally { argusPanePrimePending = null; }
    })();
    return argusPanePrimePending;
  }
  async function cachedArgusPaneInspection(source, expectedHash, expected = {}) {
    const saved = argusPaneInspectionCache.get(source);
    const valid = saved && Date.now() >= saved.inspectedAt && Date.now() - saved.inspectedAt < 60000
      && (!expectedHash || expectedHash === saved.current.source_hash)
      && (expected.revision === undefined || expected.revision === saved.current.revision)
      && (expected.jobState === undefined || expected.jobState === saved.current.job?.state);
    if (valid) {
      // Renew ahead of the unchanged hard60s evidence expiry. Foreground uses
      // still-valid evidence; the shared queue caps foreground/background at2.
      return {...saved.current, __paneInspectedAt: saved.inspectedAt};
    }
    // No valid evidence from the batch: report that (the pane shows "incomplete") and let the next batch renew it.
    // This path used to ask the server for the one file. When the server was slow, batch results aged out before
    // they were used and every file was asked for singly again: 840 requests a minute (seen 2026-11-26 06:11).
    throw new Error('Source inspection unavailable');
  }
  function argusPaneCanonicalAside(row, expectedHash) {
    const source = argusPaneSource(row?.source), hash = row?.problem_action_source_hash;
    const revision = row?.radar_disposition_revision;
    const jobState = row?.job_state ?? row?.rpa_job_state ?? row?.reingest_job?.state ?? row?.latest_job?.state;
    const barrier = argusPaneDecisionBarriers.get(source);
    if (!source || source !== row.source || row.state !== 'deferred' || row.radar_disposition !== 'deferred'
        || !Number.isSafeInteger(revision) || revision < 1 || !/^[a-f0-9]{64}$/.test(hash || '')
        || (expectedHash && expectedHash !== hash) || ['QUEUED','RUNNING','UNCERTAIN'].includes(jobState)) return null;
    if (barrier && (barrier.forceInspection || barrier.action === 'retry'
        || !Number.isSafeInteger(barrier.revision) || revision < barrier.revision
        || barrier.source_hash !== hash || (revision === barrier.revision && barrier.disposition !== 'deferred'))) return null;
    return {hash, aside: true, problem: true, active: false, uncertain: false, revision,
      authority: 'fresh_hash_bound_server_decision'};
  }
  function argusPaneStatusKey(data) {
    return JSON.stringify([data?.ledger_snapshot_at, data?.attention_count, data?.recent,
      data?.registry_coverage_gaps, data?.ledger_available, data?.ledger_partial,
      data?.monitor_heartbeat_at, data?.monitor_fresh, data?.state, data?.phase, data?.last_file, data?.ok]);
  }
  function argusPaneWatcherKey(status) {
    return JSON.stringify([status?.queue, status?.status, status?.current_phase,
      status?.last_file, status?.last_error, status?.indicator_state]);
  }
  function argusPaneSource(value) {
    const source = String(value || '').replace(/\\/g, '/').replace(/^.*?\/Library\//, '');
    return source && source.length <= 2048 && !/[\x00-\x1f\x7f:%?#]/.test(source)
      && !source.split('/').some(part => !part || part === '.' || part === '..') ? source : '';
  }
  async function inspectArgusPaneSource(source) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(V6_WORLD_DISPOSITION_PATH, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        credentials: 'same-origin', redirect: 'error', cache: 'no-store', signal: controller.signal,
        body: JSON.stringify({source, action: 'problem-inspect'}),
      });
      const value = await response.json();
      if (!response.ok || value.ok !== true || !value.current) throw new Error('Source inspection unavailable');
      return value.current;
    } finally { clearTimeout(timer); }
  }
  async function buildArgusPaneProjection(data, watcher, inspect = cachedArgusPaneInspection) {
    const now = Date.now(), snapshot = Date.parse(data?.ledger_snapshot_at || '');
    const rows = Array.isArray(data?.recent) ? data.recent : [];
    const issues = rows.filter(row => row?.state === 'issue');
    const issueKeys = new Set(issues.map(row => argusPaneSource(row.source)));
    const watchRows = Array.isArray(watcher?.queue) ? watcher.queue : [];
    const hashBySource = new Map([...rows, ...watchRows, ...(Array.isArray(data?.registry_coverage_gaps) ? data.registry_coverage_gaps : [])]
      .map(row => [argusPaneSource(row.source || row.path), row.manifest_source_hash || row.source_hash || row.sha256])
      .filter(([source, hash]) => source && /^[a-f0-9]{64}$/.test(hash || '')));
    const requested = new Set(rows.filter(row => ['issue','parked','deferred','ingesting'].includes(row?.state))
      .map(row => argusPaneSource(row.source)));
    watchRows.filter(row => ['failed','quarantined','needs_review'].includes(String(row?.phase || '').toLowerCase())
      && row.acceptance_bound !== true).forEach(row => requested.add(argusPaneSource(row.source || row.path)));
    // 2026-11-26 (Rick's go 05:12): with more sources than the pane's own bound of 128 the result below is already
    // "incomplete", so inspecting them changes nothing. Doing it anyway made every open page call the server about
    // 30 times a second without end (163 sources: 136 issue, 27 deferred). Over the bound, inspect none.
    const overBound = requested.size > 1024;
    const qualified = new Map();
    const factsBySource = new Map(rows.map(row => [argusPaneSource(row.source), {
      revision: Number.isSafeInteger(row.radar_disposition_revision) ? row.radar_disposition_revision : undefined,
      jobState: row.job_state ?? row.rpa_job_state ?? row.job?.state ?? row.latest_job?.state}]));
    let complete = data?.ledger_available === true && data.ledger_partial === false
      && Number.isSafeInteger(data.attention_count) && data.attention_count >= 0
      && issueKeys.size === issues.length && !issueKeys.has('') && issueKeys.size === data.attention_count
      && Number.isFinite(snapshot) && now >= snapshot && now - snapshot <= 30000
      && Array.isArray(watcher?.queue) && requested.size <= 1024 && !requested.has('');
    for (const row of rows) {
      const source = argusPaneSource(row.source), trusted = argusPaneCanonicalAside(row, hashBySource.get(source));
      if (trusted) {
        qualified.set(source, {...trusted, inspectedAt: snapshot});
        requested.delete(source);
      }
    }
    // 2026-11-26 permanent fix (Rick 05:27): the files are inspected in ONE request, and only while the RAG pane is on
    // screen. Before, each file was its own request, renewed every 20 s, on every open GUI page.
    const hudNode = typeof document !== 'undefined' && document.getElementById('biggyArgusRagOverview');
    const paneShown = inspect !== cachedArgusPaneInspection || !!(hudNode && !hudNode.hidden && !document.hidden);
    if (!paneShown) complete = false;
    const sources = overBound || !paneShown ? [] : [...requested].filter(Boolean), deadline = now + 45000;
    if (sources.length && inspect === cachedArgusPaneInspection) await primeArgusPaneInspections(sources).catch(() => {});
    let next = 0;
    async function worker() {
      while (next < sources.length) {
        const source = sources[next++];
        if (Date.now() > deadline) { complete = false; continue; }
        try {
          const expectedHash = hashBySource.get(source), current = await inspect(source, expectedHash, factsBySource.get(source));
          if (current.source !== source || !/^[a-f0-9]{64}$/.test(current.source_hash || '')
              || (expectedHash && current.source_hash !== expectedHash)
              || typeof current.problem !== 'boolean' || typeof current.held !== 'boolean') {
            throw new Error('Source identity changed');
          }
          const jobState = current.job?.state;
          const active = ['QUEUED','RUNNING'].includes(jobState), uncertain = jobState === 'UNCERTAIN';
          qualified.set(source, {hash: current.source_hash,
            aside: !active && !uncertain && (current.disposition === 'deferred' || current.held === true),
            inspectedAt: current.__paneInspectedAt ?? now, problem: current.problem, accepted: current.acceptance_bound === true, active, uncertain});
          if (uncertain) complete = false;
        } catch (_) { complete = false; }
      }
    }
    await Promise.all([worker(), worker()]);
    const actionable = issues.filter(row => {
      const value = qualified.get(argusPaneSource(row.source));
      return !value || (!value.aside && value.problem);
    });
    // An independently observed nonheld problem missing from the full inventory
    // is an inconsistency, never permission to declare zero from arithmetic.
    for (const [source, value] of qualified) {
      if (!value.aside && value.problem && !issueKeys.has(source)) complete = false;
    }
    for (const row of watchRows) {
      const value = qualified.get(argusPaneSource(row.source || row.path));
      const rowHash = row.source_hash || row.sha256;
      if (value && rowHash && rowHash !== value.hash) complete = false;
    }
    const activeJobs = [...qualified.values()].some(value => value.active);
    const inspectionsExpire = Math.min(...[...qualified.values()].map(value => value.inspectedAt + 60000));
    if (Date.now() >= inspectionsExpire) complete = false;
    const view = {complete: complete && Date.now() - snapshot <= 30000,
      attention: complete ? actionable.length : null, qualified, activeJobs,
      snapshotKey: argusPaneStatusKey(data), watcherKey: argusPaneWatcherKey(watcher),
      monitorSource: argusPaneSource(data.last_file),
      recent: rows.filter(row => !qualified.get(argusPaneSource(row.source))?.aside).map(row => {
        const current = qualified.get(argusPaneSource(row.source));
        return current && !current.problem && row.state === 'issue' ? {...row, state: 'complete'} : row;
      }),
      validUntil: Math.min(Date.now() + 15000, snapshot + 30000, inspectionsExpire)};
    return view;
  }
  async function refreshArgusPaneProjection(data) {
    if (argusPaneProjectionPending) return argusPaneProjectionPending;
    argusPaneProjectionPending = (async () => {
      const epoch = argusPaneEpoch;
      const watcher = await argusRagIngestJson('/ingest-status').catch(() => null);
      await buildArgusPaneProjection(data, watcher);
      // A cold bounded scan may outlast the overview clock. Qualify against a
      // freshly fetched identical inventory, never an old zero against new rows.
      const response = await fetch(V6_WORLD_STATUS_PATH, {cache: 'no-store'});
      if (!response.ok) throw new Error('Fresh Library inventory unavailable');
      const fresh = await response.json();
      if (epoch !== argusPaneEpoch || argusPaneInventoryKey(fresh, watcher) !== argusPaneInventoryKey(data, watcher)) {
        argusPaneProjection = null;
        return {data: fresh, view: null};
      }
      const refreshed = await buildArgusPaneProjection(fresh, watcher);
      if (epoch !== argusPaneEpoch) return {data: fresh, view: null};
      argusPaneProjection = refreshed;
      clearTimeout(argusPaneExpiryTimer);
      const installed = argusPaneProjection;
      argusPaneExpiryTimer = setTimeout(() => {
        if (argusPaneProjection !== installed) return;
        argusPaneProjection = null;
        const hud = document.getElementById('biggyArgusRagOverview');
        if (hud && !hud.hidden) renderArgusRagOverview(lastGoodRagWorldStatus);
      }, Math.max(0, installed.validUntil - Date.now() + 1));
      return {data: fresh, view: argusPaneProjection};
    })();
    try { return await argusPaneProjectionPending; }
    finally { argusPaneProjectionPending = null; }
  }
  function currentArgusPaneProjection(data = lastGoodRagWorldStatus, watcher) {
    return argusPaneProjection?.validUntil > Date.now()
      && argusPaneProjection.snapshotKey === argusPaneStatusKey(data)
      && (watcher === undefined || argusPaneProjection.watcherKey === argusPaneWatcherKey(watcher))
        ? argusPaneProjection : null;
  }
  function argusPaneWatcherRows(status, view) {
    return (Array.isArray(status?.queue) ? status.queue : []).filter(row => {
      const value = view?.qualified.get(argusPaneSource(row.source || row.path));
      const rowHash = row.source_hash || row.sha256;
      return row.acceptance_bound !== true && !(value?.aside && (!rowHash || rowHash === value.hash));
    });
  }

  function renderArgusRagOverview(status) {
    const hud = ensureArgusRagOverview();
    if (!hud) return;
    const summary = hud.querySelector('#biggyArgusRagSummary');
    if (!summary) return;
    const evidenceOpen = summary.querySelector('.biggy-argus-rag-evidence')?.open === true;
    // Owner presentation preference, 2026-10-29: keep the five-item preview off.
    // Do not restore automatically when issues clear; discuss restoration first.
    // Counts, full problem inventory, dispositions and source records are unchanged.
    const showRecentPreview = false;
    const data = status && typeof status === 'object' ? status : {};
    const pane = currentArgusPaneProjection(data);
    const state = String(data.state || 'offline').toLowerCase();
    const phase = String(data.phase || '').trim();
    const monitorAt = Date.parse(data.monitor_heartbeat_at || '');
    const monitorFresh = data.monitor_fresh === true && Number.isFinite(monitorAt)
      && Date.now() >= monitorAt && Date.now() - monitorAt <= 90000;
    const ingesting = pane?.activeJobs || (monitorFresh && (state === 'active' || /^(detected|queued|indexing|extracting|embedding|active)$/i.test(phase)));
    const reconnecting = state === 'monitor_offline' || phase === 'reconnecting' || !monitorFresh;
    const heldLastFailure = pane?.complete && pane.qualified.get(argusPaneSource(data.last_file))?.aside === true;
    const issue = !data.ok || ((state === 'error' || /^(failed|quarantined)$/i.test(phase)) && !heldLastFailure);
    const attention = pane?.complete ? pane.attention : null;
    const ledgerKnown = data.ledger_available === true;
    const ledgerPartial = data.ledger_partial === true;
    const stateClass = issue || attention > 0 ? 'is-issue' : ((ingesting || reconnecting || !ledgerKnown || ledgerPartial || attention === null) ? 'is-ingesting' : 'is-ready');
    const stateText = issue ? 'INGEST STATUS UNAVAILABLE'
      : (reconnecting ? (state === 'monitor_offline' || phase === 'reconnecting' ? 'INGEST MONITOR RECONNECTING' : 'INGEST MONITOR UNAVAILABLE OR STALE')
        : !ledgerKnown || attention === null ? 'MONITOR READY · LIBRARY ATTENTION UNKNOWN'
          : ledgerPartial ? 'MONITOR READY · LIBRARY COVERAGE PARTIAL'
        : (attention > 0 ? 'LIBRARY ATTENTION REQUIRED' : ingesting ? (pane?.activeJobs && !/^(detected|queued|indexing|extracting|embedding|active)$/i.test(phase) ? 'SAVED INGEST JOB PENDING' : `INGESTING${phase ? ` // ${phase.toUpperCase()}` : ''}`) : 'Library ready'));
    const metric = (value) => value !== null && value !== undefined && Number.isFinite(Number(value)) ? Number(value).toLocaleString() : '—';
    const latency = data.latency_ms != null && Number.isFinite(Number(data.latency_ms)) ? `${Math.round(Number(data.latency_ms))} ms` : '—';
    const currentSource = String(data.last_file || '').replace(/\\/g, '/').replace(/^.*?\/Library\//, '').replace(/^\/+/, '');
    const currentFile = currentSource.split('/').filter(Boolean).pop() || '';
    const recent = pane?.recent || [];
    const failures = recent.filter((row) => String(row && row.state || '').toLowerCase() === 'issue');
    const currentRow = ingesting && currentFile && !failures.some(row => row.source === currentSource) ? {
      state: 'ingesting', file: currentFile, source: currentSource,
      phase: phase || 'ingesting', reason: '', current: true,
    } : null;
    const retainedProcessing = recent.filter(row => row.state === 'ingesting' && (!currentRow || row.source !== currentSource));
    const completed = recent.filter(row => !['issue', 'ingesting'].includes(row.state));
    // Attention is first; retained processing is never called proof of a live job.
    const cards = failures.concat(currentRow ? [currentRow] : [], retainedProcessing, completed).slice(0, 5);
    const clockText = (row) => row.current ? 'Live monitor'
      : row.clock_state === 'known' && row.updated_at ? 'Record updated ' + row.updated_at
        : row.clock_state === 'future' ? 'Record clock is in the future' : 'Record clock unavailable';
    const radar = cards.length ? cards.map((row) => {
      const rowState = String(row && row.state || 'unknown').toLowerCase();
      const rowPhase = String(row && row.phase || 'unknown').toLowerCase();
      const file = String(row && row.file || row && row.source || 'unknown file');
      const review = ['needs_review', 'project_review_required'].includes(rowPhase);
      const detail = rowState === 'deferred' ? 'DEFERRED · QUALITY WARNING RETAINED'
        : rowState === 'parked' ? 'PARKED · OWNER DECISION'
        : review ? 'REVIEW REQUIRED'
        : rowState === 'issue' ? String(row.reason || row.phase || 'Attention required')
          : rowState === 'ingesting' ? (row.current ? 'LIVE ' : 'RETAINED PHASE: ') + rowPhase
            : row.resolution === 'indexed_metadata' ? 'INDEXED · PRODUCER METADATA'
              : rowState === 'complete' && ['indexed', 'indexed_via_sidecar', 'duplicate', 'resolved'].includes(rowPhase) ? rowPhase : 'UNKNOWN PHASE: ' + rowPhase;
      const actionable = review || ['issue', 'deferred', 'parked'].includes(rowState);
      const source = String(row.source || '');
      const folder = source.includes('/') ? source.slice(0, source.lastIndexOf('/')) : '';
      const details = `${folder ? `<small class="biggy-argus-rag-source">${esc(folder)}</small>` : ''}<small class="biggy-argus-rag-detail">${esc(detail)}</small><small class="biggy-argus-rag-clock">${esc(clockText(row))}</small>`;
      if (actionable) {
        const encoded = encodeURIComponent(JSON.stringify({ file, source: String(row.source || ''), reason: String(row.reason || (review ? 'Review required' : '')), phase: rowPhase, quality_state: String(row.quality_state || '') }));
        return `<li class="is-${esc(rowState)}"><button type="button" data-argus-ingest-action="${encoded}" title="${review ? 'Show review details' : 'Single-click for ingestion actions'}"><i>◆</i><b>${esc(file)}</b>${details}</button></li>`;
      }
      return `<li class="is-${esc(rowState)}"><i>◆</i><b>${esc(file)}</b>${details}</li>`;
    }).join('') : `<li class="is-empty"><small>${ledgerKnown && !ledgerPartial ? 'No Library failures or reviews in this feed.' : ledgerPartial ? 'Library coverage is partial; attention may be incomplete.' : 'Library ledger unavailable; attention is unknown.'}</small></li>`;
    const shownAttention = cards.filter(row => row.state === 'issue').length;
    const coverage = data.ledger_available === true
      ? `${showRecentPreview ? `${shownAttention} of ${attention ?? 'unknown'} actionable items shown · ${cards.length} radar rows` : `${attention ?? 'unknown'} actionable items`} · Global Library${ledgerPartial ? ' · PARTIAL COVERAGE' : ''}`
      : 'Library ledger unavailable; retained evidence is not a complete queue';
    const noAttention = ledgerKnown && !ledgerPartial && attention === 0 ? '<small>No active Library attention.</small>' : '';
    const monitorClock = (data.monitor_heartbeat_at || 'unavailable') + ' · ' + (data.monitor_clock_state || 'unqualified') + (Number.isFinite(data.monitor_age_seconds) ? ' · age ' + data.monitor_age_seconds + 's' : '');
    summary.innerHTML = '<div class="biggy-argus-rag-title">A.R.G.U.S.</div>'
      + '<div class="biggy-argus-rag-subtitle">AUGMENTED RETRIEVAL &amp; GROUNDED UNDERSTANDING SYSTEM</div>'
      + '<div class="biggy-argus-rag-section">SYSTEM STATUS</div>'
      + `<div class="biggy-argus-rag-state ${stateClass}">● ${esc(stateText)}</div>`
      + '<dl class="biggy-argus-rag-metrics">'
      + `<div><dt>NODE COUNT</dt><dd>${metric(data.node_count)}</dd></div>`
      + `<div><dt>LINK COUNT</dt><dd>${metric(data.link_count)}</dd></div>`
      + `<div><dt>LATENCY</dt><dd>${latency}</dd></div>`
      + `<div><dt>STORE COUNT</dt><dd>${metric(data.store_count)}</dd></div>`
      + '</dl>'
      + '<div class="biggy-argus-rag-radar-label">LIBRARY INGEST RADAR // ATTENTION FIRST</div>'
      + `<small>${esc(coverage)}</small>${noAttention}`
      + '<div class="biggy-argus-ingest-dialog-actions biggy-argus-rag-problem-actions"><button type="button" data-problem-inventory>VIEW ALL PROBLEM FILES</button></div>'
      + (showRecentPreview ? `<ol class="biggy-argus-rag-radar">${radar}</ol>` : '')
      + `<small class="biggy-argus-rag-monitor">${monitorFresh ? 'Ingest monitor current' : 'Ingest monitor stale or unavailable'}${ingesting ? ' · ' + esc(phase) + (currentFile && !heldLastFailure ? ' · ' + esc(currentFile) : '') : ''}</small>`
      + `<details class="biggy-argus-rag-evidence"${evidenceOpen ? ' open' : ''}><summary>Coverage &amp; freshness details</summary>`
      + `<small>${ledgerKnown && !ledgerPartial ? 'Global Library actionable inventory.' : 'Library coverage is incomplete or unavailable.'}</small>`
      + `<small>Ledger saved ${esc(data.ledger_observed_at || 'unavailable')} · Monitor heartbeat ${esc(monitorClock)}</small></details>`;
    summary.querySelector('[data-problem-inventory]')?.addEventListener('click', openArgusProblemInventory);
    summary.querySelectorAll('[data-argus-ingest-action]').forEach((button) => {
      button.addEventListener('pointerdown', (event) => event.stopPropagation());
      button.addEventListener('dblclick', (event) => {
        event.preventDefault();
        event.stopPropagation();
      });
      button.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        try { openArgusIngestDialog(JSON.parse(decodeURIComponent(button.dataset.argusIngestAction))); } catch (_) {}
      });
    });
  }

  let ragWorldStatusFailures = 0;
  let lastGoodRagWorldStatus = null;
  let ragWorldObservedIngesting = false;

  function refreshVisibleRagWorldAfterIngest() {
    const host = document.getElementById('mainChat');
    const current = document.getElementById('biggyV6World');
    if (!host || !current || current.dataset.ragVisible !== '1') return;
    installBiggyV6World(host);
    const replacement = document.getElementById('biggyV6World');
    if (replacement) {
      replacement.dataset.ragVisible = '1';
      replacement.dataset.ragHomePending = '1';
    }
    galaxyFilterTreePromise = null;
    const filterDialog = document.getElementById('biggyTravelMapDialog');
    const filterState = filterDialog?.querySelector('#biggyGalaxyFilterState');
    if (filterDialog && filterState && !filterState.hidden) refreshGalaxyFilterPanel(filterDialog);
  }

  function noteRagWorldStatusFailure() {
    ragWorldStatusFailures += 1;
    // The ingest API and the browser do not always restart in lock-step. A
    // single missed poll must not replace known-good operator truth with a
    // red status card. Only declare the feed unavailable after three misses.
    if (ragWorldStatusFailures >= 3 || !lastGoodRagWorldStatus) {
      renderArgusRagOverview(lastGoodRagWorldStatus ? {...lastGoodRagWorldStatus, state: 'monitor_offline', phase: 'reconnecting', monitor_online: false, monitor_fresh: false, feed_unavailable: true} : {ok: false, state: 'offline'});
    }
  }

  let ragWorldPollInFlight = false;
  async function pollRagWorldState() {
    if (ragWorldPollInFlight) return;
    ragWorldPollInFlight = true;
    try {
      const response = await fetch(V6_WORLD_STATUS_PATH, { cache: 'no-store' });
      if (!response.ok) {
        noteRagWorldStatusFailure();
        return;
      }
      let status = await response.json();
      if (argusPaneProjection && (JSON.stringify([status.attention_count, status.recent, status.registry_coverage_gaps, status.ledger_available, status.ledger_partial])
          !== JSON.stringify([lastGoodRagWorldStatus?.attention_count, lastGoodRagWorldStatus?.recent, lastGoodRagWorldStatus?.registry_coverage_gaps, lastGoodRagWorldStatus?.ledger_available, lastGoodRagWorldStatus?.ledger_partial])
          || status.monitor_fresh !== true || status.ok !== true || status.state === 'error' || status.state === 'active'
          || /^(detected|queued|indexing|extracting|embedding|active|failed|quarantined|reconnecting)$/i.test(status.phase || ''))) {
        argusPaneProjection = null;
        lastGoodRagWorldStatus = status;
        renderArgusRagOverview(status);
      }
      const projection = await refreshArgusPaneProjection(status);
      status = projection.data;
      ragWorldStatusFailures = 0;
      lastGoodRagWorldStatus = status;
      renderArgusRagOverview(status);
      const phase = String(status && status.phase || '').toLowerCase();
      const state = String(status && status.state || '').toLowerCase();
      const ingesting = state === 'active' || /^(detected|queued|indexing|extracting|embedding|active)$/i.test(phase);
      if (ingesting) ragWorldObservedIngesting = true;
      else if (ragWorldObservedIngesting && !/^(failed|quarantined)$/i.test(phase) && state !== 'error') {
        ragWorldObservedIngesting = false;
        refreshVisibleRagWorldAfterIngest();
      }
      const file = String(status && status.last_file || '').trim();
      if (file && (state === 'error' || phase === 'failed' || phase === 'quarantined')) {
        postRagTrace({ state: 'failed', source: file, reason: status.last_error || phase });
      }
    } catch (_) {
      noteRagWorldStatusFailure();
    } finally { ragWorldPollInFlight = false; }
  }

  function clearBiggyV6World(mainChat) {
    if (!mainChat) return;
    mainChat.querySelectorAll('.biggy-v6-world, .biggy-v6-world-fallback')
      .forEach((node) => node.remove());
  }

  function installStaticStarfield(mainChat) {
    if (!mainChat || mainChat.querySelector('.biggy-static-starfield')) return;
    const canvas = document.createElement('canvas');
    canvas.className = 'biggy-static-starfield';
    canvas.setAttribute('aria-hidden', 'true');
    canvas.setAttribute('data-testid', 'biggy-static-starfield');
    // This deliberately replaces the old repeating CSS tile with a V6-like
    // atmosphere: 1,800 points on
    // a spherical shell (r=900..2500), viewed through the same slow orbital
    // motion.  It is a small 2D projection only -- no ForceGraph/WebGL or
    // graph simulation is created until the operator actually selects RAG:
    // the composition is present without loading the RAG graph at landing.
    // Keeping the atmosphere in the same visual family avoids the landing
    // page feeling like it switches to a different universe on first RAG use.
    let stars = [];
    let frame = 0;
    let lastPaint = 0;
    let width = 0;
    let height = 0;
    let pixelRatio = 1;
    const randomFrom = (seedState) => {
      seedState.value = (seedState.value * 1664525 + 1013904223) >>> 0;
      return seedState.value / 4294967296;
    };
    const draw = () => {
      if (!canvas.isConnected) return;
      const rect = mainChat.getBoundingClientRect();
      width = Math.max(1, Math.round(rect.width));
      height = Math.max(1, Math.round(rect.height));
      pixelRatio = Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = Math.round(width * pixelRatio);
      canvas.height = Math.round(height * pixelRatio);
      const context = canvas.getContext('2d');
      if (!context) return;
      context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
      const seedState = { value: ((width * 73856093) ^ (height * 19349663) ^ 0x6d2b79f5) >>> 0 };
      stars = Array.from({ length: 1800 }, () => {
        const radius = 900 + randomFrom(seedState) * 1600;
        const theta = randomFrom(seedState) * Math.PI * 2;
        const phi = Math.acos(2 * randomFrom(seedState) - 1);
        return {
          x: radius * Math.sin(phi) * Math.cos(theta),
          y: radius * Math.sin(phi) * Math.sin(theta),
          z: radius * Math.cos(phi),
        };
      });
      paint(performance.now(), true);
    };
    const paint = (now, force) => {
      if (!canvas.isConnected) return;
      // Thirty frames/sec is plenty for the V6-scale orbit and is materially
      // lighter than bringing the RAG WebGL scene alive at landing.
      if (!force && now - lastPaint < 33) {
        frame = requestAnimationFrame(paint);
        return;
      }
      lastPaint = now;
      const context = canvas.getContext('2d');
      if (!context || !width || !height) return;
      context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
      context.clearRect(0, 0, width, height);
      // Match the V6 viewport's visible slow drift without creating its WebGL
      // graph at landing.  The former rate was effectively static to the eye.
      // Same orbital direction as the lazy-loaded RAG world. The landing
      // field stays lightweight, but it must not reverse when RAG opens.
      const yaw = -now * 0.000033;
      const cos = Math.cos(yaw);
      const sin = Math.sin(yaw);
      const focal = Math.min(width, height) * 0.70;
      const cameraZ = 2400;
      for (const star of stars) {
        // Same asymmetric X/Y/Z scale as the RAG world source field, so the
        // boot atmosphere and lazy-loaded world read as one cockpit view.
        const sourceX = star.x * 1.55;
        const sourceY = star.y * 1.35;
        const sourceZ = star.z * 1.2;
        const x = sourceX * cos - sourceZ * sin;
        const z = sourceX * sin + sourceZ * cos;
        const depth = cameraZ - z;
        if (depth <= 180) continue;
        const scale = focal / depth;
        const sx = width / 2 + x * scale;
        const sy = height / 2 - sourceY * scale;
        if (sx < -3 || sx > width + 3 || sy < -3 || sy > height + 3) continue;
        const size = Math.max(0.42, Math.min(1.9, 1.9 * scale * 3.4));
        const alpha = Math.max(0.24, Math.min(1, 0.52 + scale * 0.8));
        context.fillStyle = `rgba(181,202,255,${alpha})`;
        context.fillRect(sx, sy, size, size);
      }
      if (!window.matchMedia || !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        frame = requestAnimationFrame(paint);
      }
    };
    mainChat.insertBefore(canvas, mainChat.firstChild);
    draw();
    window.addEventListener('resize', draw, { passive: true });
  }

  function installBiggyV6World(mainChat) {
    if (!mainChat) return;
    ragWorldReady = false;
    pendingRagTrace = null;
    clearBiggyV6World(mainChat);
    installStaticStarfield(mainChat);

    const fallback = el('div', 'biggy-v6-world-fallback');
    fallback.dataset.biggyLayer = 'galaxy-fallback';
    fallback.setAttribute('data-testid', 'biggy-v6-world-fallback');
    fallback.innerHTML = '<div class="msg">3D world unavailable'
      + '<small id="biggyV6WorldFallbackReason">\u2014</small></div>';
    mainChat.appendChild(fallback);

    if (!hasWebGLSupport()) {
      showV6WorldFallback(fallback, 'WebGL not supported in this browser');
      return;
    }

    const iframe = el('iframe', 'biggy-v6-world');
    iframe.dataset.biggyLayer = 'galaxy';
    iframe.id = 'biggyV6World';
    // Keep the newly mounted WebGL world behind the animated boot field until
    // it confirms the exact HOME camera.  This prevents the native wide/close
    // first frame from flashing before the RAG panel settles.
    iframe.dataset.ragStage = '1';
    iframe.setAttribute('data-testid', 'biggy-v6-world');
    iframe.setAttribute('title', 'A.R.G.U.S. \u2014 3D memory graph');
    iframe.setAttribute('referrerpolicy', 'no-referrer');
    iframe.src = `${V6_WORLD_PATH}?v=${encodeURIComponent(BUILD_ID)}`;
    // Chrome's own fullscreen (F11 / browser wrapper) resizes the top-level
    // page, but ForceGraph3D retains the dimensions captured when it was
    // constructed. Reconcile only on a real outer-window resize and only if
    // the iframe's measured dimensions changed. This is intentionally not a
    // ResizeObserver or animation loop: it cannot continuously re-render a
    // static display and drive the TD fans.
    let lastGalaxySize = '';
    let galaxyResizeTimer = null;
    const syncGalaxyCanvasSize = () => {
      galaxyResizeTimer = null;
      if (document.getElementById('biggyV6World') !== iframe) return;
      try {
        const rect = iframe.getBoundingClientRect();
        const width = Math.max(1, Math.round(rect.width));
        const height = Math.max(1, Math.round(rect.height));
        const size = `${width}x${height}`;
        if (size === lastGalaxySize) return;
        const inner = iframe.contentWindow;
        const graph = inner && inner.__os && inner.__os.Graph;
        if (!graph) return;
        graph.width(width).height(height);
        lastGalaxySize = size;
      } catch (_) {}
    };
    const scheduleGalaxyCanvasSize = () => {
      if (galaxyResizeTimer !== null) clearTimeout(galaxyResizeTimer);
      galaxyResizeTimer = setTimeout(syncGalaxyCanvasSize, 120);
    };
    window.addEventListener('resize', scheduleGalaxyCanvasSize);
    iframe.addEventListener('error', () => {
      showV6WorldFallback(fallback, 'local V6 viewer unreachable');
      iframe.remove();
    });
    iframe.addEventListener('load', () => {
      // The proxy injects Biggy's chrome reset before this document paints.
      // Do not mutate the iframe after load: that was the visible native-V6
      // flash between Hermes boot and the finished Biggy shell.
      // The graph module exposes window.__os only after it finishes
      // building the ForceGraph3D scene; if that never appears (WebGL
      // context creation failed inside the frame, or the Three.js CDN
      // import couldn't be reached), surface the fallback instead of a
      // silently blank canvas.
      // Module imports and a 1,100+ node first layout can legitimately take
      // more than four seconds after a cold browser start. Poll readiness for
      // a bounded window instead of painting a false failure over a graph
      // that is still initializing.
      const readyStartedAt = Date.now();
      const checkGalaxyReady = () => {
        if (document.getElementById('biggyV6World') !== iframe) return;
        let booted = false;
        try {
          booted = !!(iframe.contentWindow
            && iframe.contentWindow.__os
            && iframe.contentWindow.__biggyRagTraceReady);
        } catch (_) {
          booted = false;
        }
        if (booted) {
          fallback.classList.remove('is-active');
          try {
            iframe.contentWindow.postMessage(
              { type: 'biggy-argus-state', state: argusOrbState },
              window.location.origin,
            );
            iframe.contentWindow.postMessage(
              { type: 'biggy-rag-visibility', visible: iframe.dataset.ragVisible === '1' },
              window.location.origin,
            );
          } catch (_) {}
          scheduleGalaxyCanvasSize();
          return;
        }
        if (Date.now() - readyStartedAt >= 20000) {
          showV6WorldFallback(fallback, 'graph failed to initialize (check network access)');
          return;
        }
        setTimeout(checkGalaxyReady, 250);
      };
      setTimeout(checkGalaxyReady, 250);
      scheduleGalaxyCanvasSize();
      setTimeout(scheduleGalaxyCanvasSize, 700);
      // The ingest watcher is authoritative for a path that failed before it
      // could be retrieved.  Polling it here paints only that known bad edge.
      pollRagWorldState().catch(() => {});
    });
    mainChat.appendChild(iframe);
    scheduleGalaxyCanvasSize();
    setTimeout(scheduleGalaxyCanvasSize, 500);
  }

  function makeHeader() {
    const header = el('div', 'biggy-brand-header');
    header.dataset.biggyLayer = 'header';
    const controls = el('div', 'biggy-brand-controls');
    const ptt = el('button');
    ptt.id = 'biggyPtt';
    ptt.type = 'button';
    ptt.setAttribute('data-testid', 'biggy-ptt');
    ptt.title = 'Foot-pedal PTT status';
    ptt.dataset.pttReadiness = 'unavailable';
    ptt.textContent = 'PTT · Link';
    controls.appendChild(ptt);
    controls.appendChild(makeVisionControl());
    const route = el('button');
    route.id = 'biggyAudioRoute';
    route.type = 'button';
    route.setAttribute('data-testid', 'biggy-audio-route');
    route.title = 'Cycle Room / Headset / Mute audio';
    route.textContent = 'ROOM';
    controls.appendChild(route);
    header.appendChild(controls);
    const status = el('div', 'biggy-brand-status');
    status.setAttribute('aria-label', 'A.R.G.U.S. controls');
    header.appendChild(status);
    return header;
  }

  // Accepted A.R.G.U.S. cockpit Object. The custom element owns the Orb,
  // menu, name, and readout geometry while Biggy remains the state and action
  // owner. The prompt bar remains an independent fixed page anchor.
  function makeReactorDock() {
    const dock = el('div', 'biggy-argus-reactor');
    dock.id = 'biggyArgusReactor';
    dock.dataset.biggyLayer = 'reactor';
    dock.setAttribute('data-testid', 'biggy-reactor-dock');
    dock.innerHTML =
      `<argus-cockpit-pet id="j-orb" data-testid="biggy-argus-orb-object" role="status" aria-live="polite" aria-label="A.R.G.U.S. offline" label="A.R.G.U.S." model="—" status="offline" tracking="on"></argus-cockpit-pet>`;
    customElements.whenDefined('argus-cockpit-pet').then(() => {
      setArgusOrbState(argusOrbState);
      syncArgusOrbMenuFromHermes();
      scheduleBiggySharedCenterline();
      window.BiggyPets?.mount(document.getElementById('biggyPromptDeck'));
    });
    return dock;
  }

  function installSmedleyButton(header) {
    const btn = header && header.querySelector('#biggyOpenSmedley');
    if (!btn || btn.dataset.bound === '1') return;
    btn.dataset.bound = '1';
    btn.addEventListener('click', (event) => {
      event.preventDefault();
      openSmedleyGui();
    });
  }

  // ── Mapbox travel display (Agent map_view_model only) ─────────────────────
  const MAPBOX_CSS = 'https://cdn.jsdelivr.net/npm/mapbox-gl@3.9.4/dist/mapbox-gl.css';
  const MAPBOX_JS = 'https://cdn.jsdelivr.net/npm/mapbox-gl@3.9.4/dist/mapbox-gl.js';
  const MAP_CONFIG_URL = '/api/biggy/mapbox-public-config';
  let mapboxLoadPromise = null;
  let mapInstance = null;
  let staticMapImage = null;
  let lastMapModelKey = '';
  let lastMapViewportKey = '';
  let lastMapViewModel = null;
  let lastAttemptedViewportKey = '';
  let pendingMapCameraViewport = '';
  let pendingMapViewModel = null;
  let mapCameraFitTimer = 0;
  let mapRenderPromise = null;
  let mapZoomStep = 0;
  let mapZoomRouteKey = '';
  const MAP_CAMERA_MIN_WIDTH = 80;
  const MAP_CAMERA_MIN_HEIGHT = 80;
  const MAP_ZOOM_STEP_MIN = -4;
  const MAP_ZOOM_STEP_MAX = 6;

  function setGalaxyRenderPaused(paused) {
    const frame = document.getElementById('biggyV6World');
    if (!frame || !frame.contentWindow) return;
    try {
      frame.contentWindow.postMessage(
        { type: paused ? 'biggy-world-pause' : 'biggy-world-resume' },
        window.location.origin,
      );
    } catch (_) {}
  }

  function releaseTravelMap() {
    try {
      if (mapInstance) mapInstance.remove();
    } catch (_) {}
    mapInstance = null;
    try {
      if (staticMapImage && staticMapImage.parentNode) staticMapImage.parentNode.removeChild(staticMapImage);
    } catch (_) {}
    staticMapImage = null;
    lastMapViewportKey = '';
    setGalaxyRenderPaused(false);
    applyTravelMapZoomControls({ failed: false, loading: false });
  }

  function loadMapboxAssets() {
    if (window.mapboxgl) return Promise.resolve(window.mapboxgl);
    if (mapboxLoadPromise) return mapboxLoadPromise;
    mapboxLoadPromise = new Promise((resolve, reject) => {
      try {
        if (!document.querySelector('link[data-biggy-mapbox]')) {
          const link = document.createElement('link');
          link.rel = 'stylesheet';
          link.href = MAPBOX_CSS;
          link.setAttribute('data-biggy-mapbox', '1');
          document.head.appendChild(link);
        }
        const existing = document.querySelector('script[data-biggy-mapbox]');
        if (existing) {
          existing.addEventListener('load', () => resolve(window.mapboxgl));
          existing.addEventListener('error', () => reject(new Error('mapbox_script_failed')));
          if (window.mapboxgl) resolve(window.mapboxgl);
          return;
        }
        const script = document.createElement('script');
        script.src = MAPBOX_JS;
        script.async = true;
        script.setAttribute('data-biggy-mapbox', '1');
        script.onload = () => resolve(window.mapboxgl);
        script.onerror = () => reject(new Error('mapbox_script_failed'));
        document.head.appendChild(script);
      } catch (err) {
        reject(err);
      }
    });
    return mapboxLoadPromise;
  }

  const TRAVEL_CATEGORIES = [
    'Filter',
    'Phone',
    'Travel',
    'Planner',
    'Calendar',
    'Mail',
    'Weather',
    'Lodging',
    'Meals',
    'Entertainment',
    'Fuel',
    'Tasks',
    'Notes',
    'Alerts',
  ];
  const BIGGY_DEFAULT_WEATHER_ZIP = '32444';
  const BIGGY_WEATHER_ZIP_KEY = 'biggy.weather.zip';

  function savedWeatherZip() {
    try {
      const value = String(window.localStorage.getItem(BIGGY_WEATHER_ZIP_KEY) || '').trim();
      return /^\d{5}$/.test(value) ? value : BIGGY_DEFAULT_WEATHER_ZIP;
    } catch (_) {
      return BIGGY_DEFAULT_WEATHER_ZIP;
    }
  }

  function extractWeatherZip(value) {
    const match = String(value || '').match(/(?:^|\D)(\d{5})(?::US)?(?:\D|$)/i);
    return match ? match[1] : '';
  }

  function weatherTemperature(value) {
    if (value === null || value === undefined || value === '') return '—';
    const number = Number(value);
    return Number.isFinite(number) ? `${Math.round(number)}°` : '—';
  }

  function hasWeatherNumber(value) {
    return value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value));
  }

  function renderWeatherPanel(dlg, weather) {
    const state = dlg && dlg.querySelector('#biggyWeatherState');
    if (!state) return;
    const currentBox = state.querySelector('#biggyWeatherCurrent');
    const forecastBox = state.querySelector('#biggyWeatherForecast');
    const status = state.querySelector('#biggyWeatherStatus');
    const zipInput = state.querySelector('#biggyWeatherZip');
    const payload = weather && typeof weather === 'object' ? weather : {};
    const zipCode = extractWeatherZip(payload.zip) || (zipInput && inputWeatherZip(zipInput)) || BIGGY_DEFAULT_WEATHER_ZIP;
    if (zipInput) zipInput.value = zipCode;
    if (currentBox) {
      currentBox.replaceChildren();
      const current = payload.current && typeof payload.current === 'object' ? payload.current : {};
      const temp = document.createElement('div');
      temp.className = 'biggy-weather-current-temp';
      temp.textContent = weatherTemperature(current.temp_f);
      const copy = document.createElement('div');
      copy.className = 'biggy-weather-current-copy';
      const place = document.createElement('strong');
      place.textContent = String(payload.location || zipCode);
      const conditions = document.createElement('span');
      const detail = [
        String(current.summary || '').trim(),
        hasWeatherNumber(current.humidity_percent) ? `Humidity ${Math.round(Number(current.humidity_percent))}%` : '',
        hasWeatherNumber(current.wind_mph) ? `Wind ${Math.round(Number(current.wind_mph))} mph` : '',
      ].filter(Boolean).join(' · ');
      conditions.textContent = detail || 'Current observation pending';
      copy.append(place, conditions);
      currentBox.append(temp, copy);
    }
    if (forecastBox) {
      forecastBox.replaceChildren();
      const rows = Array.isArray(payload.forecast) ? payload.forecast.slice(0, 7) : [];
      rows.forEach((row) => {
        const card = document.createElement('article');
        card.className = 'biggy-weather-day';
        const day = document.createElement('strong');
        day.textContent = String(row.day || row.date || 'Forecast');
        const temps = document.createElement('div');
        temps.className = 'biggy-weather-day-temps';
        temps.textContent = `${weatherTemperature(row.high_f)} / ${weatherTemperature(row.low_f)}`;
        const summary = document.createElement('span');
        summary.textContent = String(row.summary || 'Forecast available');
        const precip = document.createElement('small');
        precip.textContent = hasWeatherNumber(row.precip_percent) ? `${Math.round(Number(row.precip_percent))}% precipitation` : '';
        card.append(day, temps, summary, precip);
        forecastBox.appendChild(card);
      });
      if (!rows.length) {
        const unavailable = document.createElement('div');
        unavailable.className = 'biggy-weather-unavailable';
        unavailable.textContent = String(payload.error || 'Live forecast is temporarily unavailable. Retry or enter another ZIP.');
        forecastBox.appendChild(unavailable);
      }
    }
    if (status) {
      status.className = `biggy-weather-status${payload.stale || !payload.ok ? ' is-warning' : ''}`;
      status.textContent = String(payload.warning || payload.error || `${payload.source || 'Weather service'}${payload.updated ? ` · updated ${payload.updated}` : ''}`);
    }
  }

  function inputWeatherZip(input) {
    return extractWeatherZip(input && input.value);
  }

  async function refreshWeatherPanel(dlg, requestedZip, { persist = true } = {}) {
    const state = dlg && dlg.querySelector('#biggyWeatherState');
    if (!state) return false;
    const input = state.querySelector('#biggyWeatherZip');
    const zipCode = extractWeatherZip(requestedZip) || inputWeatherZip(input) || savedWeatherZip();
    if (input) input.value = zipCode;
    if (persist) {
      try { window.localStorage.setItem(BIGGY_WEATHER_ZIP_KEY, zipCode); } catch (_) {}
    }
    const status = state.querySelector('#biggyWeatherStatus');
    if (status) {
      status.className = 'biggy-weather-status is-loading';
      status.textContent = `Loading the 5–7 day forecast for ${zipCode}…`;
    }
    try {
      const weather = await operatorFetch(`/api/biggy/pa/weather?zip=${encodeURIComponent(zipCode)}`);
      renderWeatherPanel(dlg, weather);
      return !!weather.ok;
    } catch (error) {
      renderWeatherPanel(dlg, { ok: false, zip: zipCode, error: String(error && error.message || 'Weather refresh failed.') });
      return false;
    }
  }

  function isGulfStormBriefing(briefing) {
    return !!(briefing && typeof briefing === 'object' && briefing.briefing_kind === 'gulf_storm_report');
  }

  const NOWCOAST_GULF_PRESET_URL =
    'https://nowcoast.noaa.gov/?basemap=streets&mrms=on&tropical_cyclones=on%2Cly1%3Dtropical_cyclones%2Clp1%3D' +
    'tropical_cyclone_observed_track%7Ctropical_cyclone_observed_locations%7Ctropical_cyclone_current_wind_extent%7C' +
    'tropical_cyclone_cone_of_uncertainty_forecast%7Ctropical_cyclone_track_forecast%7Ctropical_cyclone_intensity_forecast%7C' +
    'tropical_cyclone_watches_warnings%2Cly2%3Dtropical_ss%2Clp2%3Dinundation&wwa=on&satellite=on%2Cly1%3Dsatellite%2Cso1%3D' +
    'goes_longwave_imagery&zone_forecasts=on%2Cly1%3Dcoastal_marine_zone_forecasts%2Cly2%3Doffshore_zone_forecasts&' +
    'x=-9768417.593325749&y=3076843.668173871&z=5.67738&order=tropical_cyclones%2Cmrms%2Csatellite%2Czone_forecasts%2Cwwa%2Cs100%2Cnbs%2Cwater_levels';

  const DEFAULT_NOWCOAST_VIEW_MODEL = {
    schema: 'argus.nowcoast_view_model.v1',
    available: true,
    viewer_url: NOWCOAST_GULF_PRESET_URL,
    window_name: 'argus_noaa_nowcoast_viewer',
    window_features: 'width=1280,height=900,resizable=yes,scrollbars=yes',
    embed_blocked: {
      header: 'X-Frame-Options: SAMEORIGIN',
      policy_note: 'NOAA nowCOAST opens in a separate window (embedding blocked).',
    },
    official_links: [{ label: 'NOAA nowCOAST (Gulf preset)', url: NOWCOAST_GULF_PRESET_URL }],
  };

  function resolveNowcoastViewModel(radarVm) {
    if (radarVm && typeof radarVm === 'object' && radarVm.available !== false) return radarVm;
    return DEFAULT_NOWCOAST_VIEW_MODEL;
  }

  let argusNowcoastMapScriptPromise = null;

  function loadArgusNowcoastMapScript() {
    if (window.ArgusNowcoastMap) return Promise.resolve();
    if (!argusNowcoastMapScriptPromise) {
      argusNowcoastMapScriptPromise = new Promise((resolve, reject) => {
        const existing = document.querySelector('script[data-biggy-nowcoast-map]');
        if (existing) {
          existing.addEventListener('load', () => resolve());
          existing.addEventListener('error', reject);
          return;
        }
        const script = document.createElement('script');
        script.src = 'static/argus-nowcoast-map.js';
        script.async = true;
        script.dataset.biggyNowcoastMap = '1';
        script.onload = () => resolve();
        script.onerror = reject;
        document.head.appendChild(script);
      });
    }
    return argusNowcoastMapScriptPromise;
  }

  const nowcoastAutoOpenedCorrelations = new Set();
  const nowcoastAutoOpenAttemptTotals = new Map();
  const nowcoastAutoOpenTerminalFailed = new Set();
  let nowcoastDismissedCorrelation = '';

  const NOWCOAST_AUTO_OPEN_MAX_ATTEMPTS_TOTAL = 9;
  const NOWCOAST_AUTO_OPEN_ATTEMPTS_PER_INVOCATION = 3;
  const NOWCOAST_AUTO_OPEN_RETRY_MS = 400;

  function markNowcoastUserDismissed() {
    const corr = String(window.__askArgusActiveCorrelation || '').trim();
    if (corr) nowcoastDismissedCorrelation = corr;
  }

  function radarMapAutoOpenProvider(radarVm) {
    if (!radarVm || radarVm.auto_open_in_gui_dialog !== true) return '';
    return 'nowcoast';
  }

  function nowcoastDialogVisible() {
    const el = document.getElementById('biggyNowcoastBackdrop');
    return !!(el && !el.hidden);
  }

  function nowcoastDeliverySatisfied(correlationId) {
    const corr = String(correlationId || window.__askArgusActiveCorrelation || '').trim();
    if (!corr) return false;
    if (nowcoastAutoOpenedCorrelations.has(corr)) return true;
    if (corr === nowcoastDismissedCorrelation) return true;
    if (nowcoastAutoOpenTerminalFailed.has(corr)) return true;
    return false;
  }

  function shouldAutoOpenNowcoastDialog(radarVm, correlationId, liveCompletion) {
    if (!liveCompletion) return false;
    if (!radarMapAutoOpenProvider(radarVm)) return false;
    const corr = String(correlationId || window.__askArgusActiveCorrelation || '').trim();
    if (!corr) return false;
    if (nowcoastDeliverySatisfied(corr)) return false;
    if (nowcoastAutoOpenTerminalFailed.has(corr)) return false;
    return true;
  }

  function noteNowcoastAutoOpened(correlationId) {
    const corr = String(correlationId || window.__askArgusActiveCorrelation || '').trim();
    if (corr) nowcoastAutoOpenedCorrelations.add(corr);
  }

  function nowcoastAutoOpenStillValid(radarVm, correlationId, liveCompletion, guard) {
    const corr = String(correlationId || window.__askArgusActiveCorrelation || '').trim();
    if (corr && corr === nowcoastDismissedCorrelation) return false;
    const g = guard && typeof guard === 'object' ? guard : {};
    if (g.homeDismissed) return false;
    const startSid = String(g.sessionId || '').trim();
    if (startSid && currentHermesSessionId() !== startSid) return false;
    if (g.epoch != null && typeof liveTurn !== 'undefined' && liveTurn
        && liveTurn.serial() !== g.epoch) return false;
    if (!liveCompletion) return false;
    if (!radarMapAutoOpenProvider(radarVm)) return false;
    if (!corr) return false;
    if (nowcoastAutoOpenTerminalFailed.has(corr)) return false;
    if (nowcoastAutoOpenedCorrelations.has(corr)) return false;
    return true;
  }

  function nowcoastOpenProviderSucceeded(providerResult) {
    return !!providerResult && nowcoastDialogVisible();
  }

  async function tryLiveNowcoastAutoOpen(radarVm, correlationId, liveCompletion, guard) {
    const corr = String(correlationId || window.__askArgusActiveCorrelation || '').trim();
    if (nowcoastDeliverySatisfied(corr)) return true;
    if (!shouldAutoOpenNowcoastDialog(radarVm, correlationId, liveCompletion)) return false;
    const g = Object.assign({ sessionId: currentHermesSessionId() }, guard || {});
    if (g.epoch == null && typeof liveTurn !== 'undefined' && liveTurn) {
      g.epoch = liveTurn.serial();
    }
    const openGuard = Object.assign({}, g, {
      radarVm,
      correlationId: corr,
      liveCompletion,
    });
    let bursts = 0;
    while (bursts < NOWCOAST_AUTO_OPEN_ATTEMPTS_PER_INVOCATION) {
      if (!nowcoastAutoOpenStillValid(radarVm, correlationId, liveCompletion, g)) return false;
      const total = Number(nowcoastAutoOpenAttemptTotals.get(corr) || 0);
      if (total >= NOWCOAST_AUTO_OPEN_MAX_ATTEMPTS_TOTAL) {
        nowcoastAutoOpenTerminalFailed.add(corr);
        return false;
      }
      const providerOk = await openArgusNowcoastInGui(radarVm, openGuard);
      nowcoastAutoOpenAttemptTotals.set(corr, total + 1);
      if (nowcoastOpenProviderSucceeded(providerOk)) {
        noteNowcoastAutoOpened(correlationId);
        return true;
      }
      bursts += 1;
      if (!nowcoastAutoOpenStillValid(radarVm, correlationId, liveCompletion, g)) return false;
      const after = Number(nowcoastAutoOpenAttemptTotals.get(corr) || 0);
      if (after >= NOWCOAST_AUTO_OPEN_MAX_ATTEMPTS_TOTAL) {
        nowcoastAutoOpenTerminalFailed.add(corr);
        return false;
      }
      if (bursts < NOWCOAST_AUTO_OPEN_ATTEMPTS_PER_INVOCATION) {
        await new Promise((resolve) => { setTimeout(resolve, NOWCOAST_AUTO_OPEN_RETRY_MS); });
      }
    }
    return false;
  }

  function nowcoastMapDeliveryBlocksPttHydration(correlationId) {
    const corr = String(correlationId || '').trim();
    if (!corr || nowcoastDeliverySatisfied(corr)) return false;
    if (nowcoastAutoOpenTerminalFailed.has(corr)) return false;
    const total = Number(nowcoastAutoOpenAttemptTotals.get(corr) || 0);
    return total > 0 && total < NOWCOAST_AUTO_OPEN_MAX_ATTEMPTS_TOTAL;
  }

  if (!window.__biggyNowcoastDismissHook) {
    window.__biggyNowcoastDismissHook = true;
    const onNowcoastClosed = markNowcoastUserDismissed;
    document.addEventListener('argus-nowcoast-closed', onNowcoastClosed);
    window.addEventListener('argus-nowcoast-closed', onNowcoastClosed);
  }

  function openArgusNowcoastInGui(radarVm, openGuard) {
    const vm = resolveNowcoastViewModel(radarVm);
    const guard = openGuard && typeof openGuard === 'object' ? openGuard : null;
    const stillValid = () => {
      if (!guard) return true;
      return nowcoastAutoOpenStillValid(
        guard.radarVm || radarVm,
        guard.correlationId,
        guard.liveCompletion,
        guard,
      );
    };
    return loadArgusNowcoastMapScript()
      .then(() => {
        if (!(window.ArgusNowcoastMap && typeof window.ArgusNowcoastMap.open === 'function')) {
          return false;
        }
        return window.ArgusNowcoastMap.open({
          radarVm: vm,
          shouldOpen: stillValid,
        });
      })
      .then((providerResult) => nowcoastOpenProviderSucceeded(providerResult))
      .catch((error) => {
        console.error('[biggy] nowCOAST in-GUI map failed', error);
        return false;
      });
  }

  let argusMyradarDialogScriptPromise = null;

  function loadArgusMyradarDialogScript() {
    if (window.ArgusMyradarDialog) return Promise.resolve();
    if (!argusMyradarDialogScriptPromise) {
      argusMyradarDialogScriptPromise = new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = 'static/argus-myradar-dialog.js?v=storm-glass-myradar-v4-measured-height';
        script.async = true;
        script.onload = () => resolve();
        script.onerror = reject;
        document.head.appendChild(script);
      });
    }
    return argusMyradarDialogScriptPromise;
  }

  function openArgusMyradarInGui() {
    return loadArgusMyradarDialogScript()
      .then(() => (window.ArgusMyradarDialog && typeof window.ArgusMyradarDialog.open === 'function'
        ? window.ArgusMyradarDialog.open()
        : false))
      .catch((error) => {
        console.error('[biggy] MyRadar in-GUI dialog failed', error);
        return false;
      });
  }

  function wireMyradarWeatherButton(dlg) {
    const btn = dlg && dlg.querySelector('#biggyWeatherMyradarBtn');
    if (!btn) return;
    btn.onclick = () => {
      openArgusMyradarInGui();
    };
  }

  function wireNowcoastWeatherButton(dlg, radarVm) {
    const btn = dlg && dlg.querySelector('#biggyWeatherNowcoastBtn');
    if (!btn) return;
    btn.onclick = () => {
      openArgusNowcoastInGui(radarVm);
    };
  }

  function renderGulfRadarPanel(dlg, radarVm) {
    return renderGulfNowcoastPanel(dlg, radarVm);
  }

  window.__biggyOpenArgusNowcoastInGui = openArgusNowcoastInGui;
  window.__biggyTryLiveNowcoastAutoOpen = tryLiveNowcoastAutoOpen;
  window.__biggyNowcoastDialogVisible = nowcoastDialogVisible;
  window.__biggyNowcoastMapDeliveryBlocksPttHydration = nowcoastMapDeliveryBlocksPttHydration;

  function renderGulfNowcoastPanel(dlg, radarVm) {
    const panel = dlg && dlg.querySelector('#biggyGulfRadarPanel');
    if (panel) panel.hidden = true;
    wireNowcoastWeatherButton(dlg, radarVm);
    wireMyradarWeatherButton(dlg);
    return true;
  }

  function renderArgusGulfStormBriefing(dlg, briefing, radarVm) {
    if (!isGulfStormBriefing(briefing)) return false;
    const state = dlg && dlg.querySelector('#biggyWeatherState');
    if (state) state.hidden = false;
    const periods = briefing.forecast && Array.isArray(briefing.forecast.periods)
      ? briefing.forecast.periods.slice(0, 7)
      : [];
    const nhc = briefing.nhc && typeof briefing.nhc === 'object' ? briefing.nhc : {};
    const tropical = briefing.tropical && typeof briefing.tropical === 'object' ? briefing.tropical : {};
    const areas = Array.isArray(tropical.areas) ? tropical.areas : [];
    const prov = briefing.provenance && typeof briefing.provenance === 'object' ? briefing.provenance : {};
    const currents = briefing.currents && typeof briefing.currents === 'object' ? briefing.currents : {};
    const status = dlg.querySelector('#biggyWeatherStatus');
    const currentBox = dlg.querySelector('#biggyWeatherCurrent');
    const forecastBox = dlg.querySelector('#biggyWeatherForecast');
    const title = String(briefing.location_label || 'Gulf storm report');
    if (currentBox) {
      const nhcLine = [
        nhc.name && `NHC ${nhc.name} (${nhc.storm_id || ''})`.trim(),
        nhc.max_wind_mph && `${nhc.max_wind_mph} mph max winds`,
        nhc.movement && `moving ${nhc.movement}`,
        nhc.position && `at ${nhc.position}`,
      ].filter(Boolean).join(' · ');
      currentBox.innerHTML =
        `<div class="biggy-weather-current-copy">` +
        `<strong>${title}</strong>` +
        `<span>${nhcLine || String(currents.summary || 'No active Gulf storm in NHC feed')}</span>` +
        `<span>NHC advisory: ${String(nhc.advisory_issuance || prov.nhc_advisory_issuance || currents.observed_at || 'unknown')}</span>` +
        (nhc.public_advisory_url ? `<span><a href="${esc(nhc.public_advisory_url)}" target="_blank" rel="noopener noreferrer">Public advisory</a></span>` : '') +
        `</div>`;
    }
    if (forecastBox) {
      if (!periods.length) {
        forecastBox.innerHTML = '<div class="biggy-weather-unavailable">No storm-period forecast lines in this briefing.</div>';
      } else {
        forecastBox.innerHTML = periods.map((period) => (
          `<article class="biggy-weather-day">` +
          `<strong>${String(period.day || 'Period')}</strong>` +
          `<div class="biggy-weather-day-temps">${period.high_f != null ? `${period.high_f}°` : ''}${period.low_f != null ? ` / ${period.low_f}°` : ''}</div>` +
          `<span>${String(period.summary || '')}</span>` +
          `${period.precip_percent != null ? `<small>${period.precip_percent}% precip</small>` : ''}` +
          `</article>`
        )).join('');
      }
    }
    if (status) {
      status.className = 'biggy-weather-status';
      const alertNote = briefing.alerts_missing
        ? 'NWS alert API unreachable; NHC advisory remains authoritative for the Gulf storm.'
        : (Array.isArray(briefing.alerts) && briefing.alerts.length
          ? `${briefing.alerts.length} Gulf storm-related NWS alert headline(s).`
          : 'No supplemental NWS alert headlines in this briefing.');
      status.textContent = `${alertNote} ${String(prov.advisory_timestamp_note || '')}`.trim();
    }
    renderGulfNowcoastPanel(dlg, radarVm);
    return true;
  }

  function renderArgusWeatherBriefing(dlg, briefing) {
    if (!briefing || typeof briefing !== 'object') return false;
    if (isGulfStormBriefing(briefing)) {
      return renderArgusGulfStormBriefing(dlg, briefing, null);
    }
    const periods = briefing.forecast && Array.isArray(briefing.forecast.periods)
      ? briefing.forecast.periods.slice(0, 7)
      : [];
    if (!periods.length) return false;
    const currents = briefing.currents && typeof briefing.currents === 'object' ? briefing.currents : {};
    const explicitZip = extractWeatherZip(briefing.location_echo);
    const source = briefing.source && typeof briefing.source === 'object' ? briefing.source : {};
    renderWeatherPanel(dlg, {
      ok: true,
      zip: explicitZip || savedWeatherZip(),
      location: String(currents.location || briefing.location_label || briefing.location_echo || explicitZip || 'Weather forecast'),
      source: source.provider === 'weather_underground_twc' ? 'Weather Underground / The Weather Company' : String(source.provider || 'A.R.G.U.S. weather briefing'),
      updated: String(currents.observed_at || ''),
      current: {
        temp_f: currents.temp_f,
        summary: String(currents.summary || ''),
        humidity_percent: currents.humidity_percent,
        wind_mph: currents.wind_mph,
      },
      forecast: periods.map((period) => ({
        day: period.day,
        date: period.date,
        high_f: period.high_f,
        low_f: period.low_f,
        precip_percent: period.precip_percent,
        summary: period.summary,
      })),
      stale: false,
      warning: '',
    });
    if (explicitZip) {
      try { window.localStorage.setItem(BIGGY_WEATHER_ZIP_KEY, explicitZip); } catch (_) {}
    }
    return true;
  }

  function railCategoryKey(label) {
    return String(label || '').trim().toLowerCase();
  }

  let galaxyFilterTreePromise = null;
  let galaxyFilterSelectedPath = '';
  let galaxyFilterSelectedCount = 0;

  function galaxyWorldFrame() {
    return document.getElementById('biggyV6World');
  }

  function postGalaxyFilterFocus(path) {
    const frame = galaxyWorldFrame();
    if (!ragWorldReady || !frame || !frame.contentWindow) return false;
    frame.contentWindow.postMessage({
      type: 'biggy-galaxy-filter-focus',
      path: String(path || ''),
    }, window.location.origin);
    return true;
  }

  function ragLibraryViewerUrl(rel) {
    const s = String(rel || '').trim();
    if (!s || s.startsWith('/') || s.startsWith('~') || s.includes('\\') || s.includes('\0')) return null;
    if (s.split('/').some((p) => p === '' || p === '.' || p === '..')) return null;
    const lower = s.toLowerCase();
    const encoded = encodeURIComponent(s).replace(/%2F/g, '/');
    if (/\.(pdf|docx?|xlsx?|pptx?)$/.test(lower)) return `/api/biggy/rag/preview/${encoded}`;
    return `/api/biggy/rag-file?path=${encodeURIComponent(s)}`;
  }

  function formatArgusIngestPhase(item) {
    if (!item || typeof item !== 'object') return 'UNKNOWN';
    if (item.acceptance_bound && item.historical_ledger_phase) {
      return `ACCEPTED · was ${String(item.historical_ledger_phase).toUpperCase()}`;
    }
    if (item.acceptance_bound) return 'ACCEPTED · served retrieval bound to current generation';
    return String(item.phase || 'unknown').toUpperCase();
  }

  function openGalaxyFilterDocument(path) {
    const rel = String(path || '').trim();
    if (!rel) return;
    const url = ragLibraryViewerUrl(rel);
    if (!url) return;
    documentViewerReady.then(() => window.BiggyDocumentViewer.open(url, rel.split('/').pop()));
  }

  function markGalaxyFilterSelection(path, nodeCount) {
    galaxyFilterSelectedPath = String(path || '');
    galaxyFilterSelectedCount = galaxyFilterSelectedPath ? Math.max(0, Number(nodeCount || 0)) : 0;
    const dlg = document.getElementById('biggyTravelMapDialog');
    if (!dlg) return;
    const stateEl = dlg.querySelector('#biggyGalaxyFilterStatus');
    if (stateEl) {
      stateEl.textContent = galaxyFilterSelectedPath
        ? `${galaxyFilterSelectedPath} · ${galaxyFilterSelectedCount} nodes`
        : 'Full galaxy · centered on BIGGY PROMPT';
    }
    dlg.querySelectorAll('[data-biggy-filter-path]').forEach((button) => {
      button.classList.toggle(
        'is-selected',
        button.getAttribute('data-biggy-filter-path') === galaxyFilterSelectedPath,
      );
    });
  }

  function appendGalaxyFilterRows(container, branch, depth = 0) {
    const children = branch && Array.isArray(branch.children) ? branch.children : [];
    children.forEach((item) => {
      const path = String(item && item.path || '');
      const kind = String(item && item.kind || 'folder');
      const entry = document.createElement('div');
      entry.className = `biggy-galaxy-filter-entry is-${kind}`;
      entry.setAttribute('role', 'treeitem');
      entry.setAttribute('aria-level', String(depth + 1));
      const line = document.createElement('div');
      line.className = 'biggy-galaxy-filter-line';
      line.style.paddingLeft = `${depth * 14}px`;
      let childGroup = null;
      if (kind === 'folder') {
        const expanded = depth === 0 || !!(
          galaxyFilterSelectedPath &&
          (galaxyFilterSelectedPath === path || galaxyFilterSelectedPath.startsWith(`${path}/`))
        );
        const toggle = document.createElement('button');
        toggle.type = 'button';
        toggle.className = 'biggy-galaxy-filter-toggle';
        toggle.setAttribute('aria-label', `${expanded ? 'Collapse' : 'Expand'} ${path}`);
        toggle.setAttribute('aria-expanded', String(expanded));
        toggle.textContent = expanded ? '▾' : '▸';
        childGroup = document.createElement('div');
        childGroup.className = 'biggy-galaxy-filter-children';
        childGroup.setAttribute('role', 'group');
        childGroup.hidden = !expanded;
        toggle.addEventListener('click', (event) => {
          event.preventDefault();
          event.stopPropagation();
          const nextExpanded = childGroup.hidden;
          childGroup.hidden = !nextExpanded;
          toggle.setAttribute('aria-expanded', String(nextExpanded));
          toggle.setAttribute('aria-label', `${nextExpanded ? 'Collapse' : 'Expand'} ${path}`);
          toggle.textContent = nextExpanded ? '▾' : '▸';
        });
        line.appendChild(toggle);
      } else {
        const spacer = document.createElement('span');
        spacer.className = 'biggy-galaxy-filter-toggle-spacer';
        spacer.setAttribute('aria-hidden', 'true');
        line.appendChild(spacer);
      }
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `biggy-galaxy-filter-row is-${kind}`;
      button.setAttribute('data-biggy-filter-path', path);
      button.setAttribute('data-biggy-filter-kind', kind);
      button.title = kind === 'folder'
        ? `Expand and focus galaxy on ${path}`
        : `Focus galaxy on ${path}`;
      const marker = document.createElement('span');
      marker.className = 'biggy-galaxy-filter-marker';
      marker.textContent = kind === 'folder' ? '◆' : '·';
      const label = document.createElement('span');
      label.className = 'biggy-galaxy-filter-label';
      label.textContent = String(item && item.name || path);
      button.append(marker, label);
      button.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (kind === 'folder' && childGroup) {
          childGroup.hidden = false;
          const toggle = line.querySelector('.biggy-galaxy-filter-toggle');
          if (toggle) {
            toggle.setAttribute('aria-expanded', 'true');
            toggle.setAttribute('aria-label', `Collapse ${path}`);
            toggle.textContent = '▾';
          }
        }
        if (!postGalaxyFilterFocus(path)) {
          const status = document.getElementById('biggyGalaxyFilterStatus');
          if (status) status.textContent = 'Galaxy is still starting. Try the selection again in a moment.';
        }
      });
      line.appendChild(button);
      if (kind === 'document') {
        const openButton = document.createElement('button');
        openButton.type = 'button';
        openButton.className = 'biggy-galaxy-filter-open';
        openButton.setAttribute('aria-label', `Open ${path}`);
        openButton.title = `Open ${path}`;
        openButton.textContent = '↗';
        openButton.addEventListener('click', (event) => {
          event.preventDefault();
          event.stopPropagation();
          openGalaxyFilterDocument(path);
        });
        line.appendChild(openButton);
      }
      entry.appendChild(line);
      if (kind === 'folder' && childGroup) {
        appendGalaxyFilterRows(childGroup, item, depth + 1);
        entry.appendChild(childGroup);
      }
      container.appendChild(entry);
    });
  }

  function renderGalaxyFilterPanel(dlg, payload) {
    const tree = dlg && dlg.querySelector('#biggyGalaxyFilterTree');
    const status = dlg && dlg.querySelector('#biggyGalaxyFilterStatus');
    if (!tree || !status) return;
    tree.replaceChildren();
    const root = payload && payload.root;
    if (!root || !Array.isArray(root.children)) {
      dlg.dataset.galaxyDirectoryState = 'error';
      status.textContent = 'Directory tree unavailable.';
      return;
    }
    appendGalaxyFilterRows(tree, root, 0);
    status.textContent = galaxyFilterSelectedPath
      ? galaxyFilterSelectedPath
      : `Full galaxy · ${Number(payload.node_count || 0).toLocaleString()} browsable nodes`;
    markGalaxyFilterSelection(galaxyFilterSelectedPath, galaxyFilterSelectedCount);
    dlg.dataset.galaxyDirectoryState = 'ready';
  }

  async function refreshGalaxyFilterPanel(dlg) {
    if (dlg) dlg.dataset.galaxyDirectoryState = 'loading';
    const status = dlg && dlg.querySelector('#biggyGalaxyFilterStatus');
    if (status) status.textContent = 'Loading bounded RAG directory tree…';
    if (!galaxyFilterTreePromise) {
      galaxyFilterTreePromise = fetch(V6_WORLD_TREE_PATH, {
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { Accept: 'application/json' },
      }).then(async (response) => {
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(String(payload.error || `HTTP ${response.status}`));
        return payload;
      }).catch((error) => {
        galaxyFilterTreePromise = null;
        throw error;
      });
    }
    try {
      renderGalaxyFilterPanel(dlg, await galaxyFilterTreePromise);
    } catch (error) {
      if (dlg) dlg.dataset.galaxyDirectoryState = 'error';
      if (status) status.textContent = `Directory tree unavailable: ${String(error && error.message || 'unknown error')}`;
    } finally {
      galaxyFilterTreePromise = null;
    }
  }

  function mapRecCategoryToRail(category) {
    const c = String(category || '').trim().toLowerCase();
    if (c === 'planner') return 'planner';
    if (c === 'filter') return 'filter';
    if (c === 'phone' || c === 'sms' || c === 'text' || c === 'call') return 'phone';
    if (!c || c === 'travel') return 'travel';
    if (c === 'weather' || c === 'radar') return 'weather';
    if (c === 'lodging' || c === 'hotel') return 'lodging';
    if (c === 'meals' || c === 'meal' || c === 'restaurant' || c === 'steakhouse' || c === 'dining') {
      return 'meals';
    }
    if (c === 'entertainment' || c === 'event' || c === 'shows') return 'entertainment';
    if (c === 'fuel' || c === 'gas') return 'fuel';
    if (c === 'mail' || c === 'email' || c === 'inbox') return 'mail';
    if (c === 'task' || c === 'tasks' || c === 'todo') return 'tasks';
    if (c === 'note' || c === 'notes') return 'notes';
    if (c === 'alert' || c === 'alerts' || c === 'status') return 'alerts';
    if (c === 'calendar' || c === 'schedule') return 'calendar';
    return 'travel';
  }

  function operatorPanel(dlg, key) {
    return dlg ? dlg.querySelector(`[data-biggy-operator-panel="${key}"]`) : null;
  }

  function clearOperatorPanel(panel) {
    if (panel) panel.replaceChildren();
  }

  function operatorHeading(text) {
    const heading = document.createElement('div');
    heading.className = 'biggy-operator-panel-title';
    heading.textContent = text;
    return heading;
  }

  function operatorMessage(panel, text, state) {
    clearOperatorPanel(panel);
    const message = document.createElement('p');
    message.className = `biggy-operator-message ${state ? `is-${state}` : ''}`;
    message.textContent = text;
    panel.appendChild(message);
  }

  async function operatorFetch(url, options = {}) {
    const method = String(options.method || 'GET').toUpperCase();
    const fetchOptions = { credentials: 'same-origin', method };
    if (method !== 'GET' && options.body !== undefined) {
      fetchOptions.headers = { 'Content-Type': 'application/json' };
      fetchOptions.body = JSON.stringify(options.body);
    }
    const response = await fetch(url, fetchOptions);
    let payload = {};
    try { payload = await response.json(); } catch (_) {}
    if (!response.ok) throw new Error(String((payload && payload.error) || `HTTP ${response.status}`));
    return payload && typeof payload === 'object' ? payload : {};
  }

  function appendOperatorRow(panel, primary, secondary, state) {
    const row = document.createElement('div');
    row.className = `biggy-operator-row ${state ? `is-${state}` : ''}`;
    const title = document.createElement('div');
    title.className = 'biggy-operator-row-title';
    title.textContent = primary;
    row.appendChild(title);
    if (secondary) {
      const detail = document.createElement('div');
      detail.className = 'biggy-operator-row-detail';
      detail.textContent = secondary;
      row.appendChild(detail);
    }
    panel.appendChild(row);
    return row;
  }

  function operatorButton(label, tone = '') {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = `biggy-operator-btn${tone ? ` is-${tone}` : ''}`;
    button.textContent = label;
    return button;
  }

  function operatorField(label, name, type = 'text', value = '') {
    const wrapper = document.createElement('label');
    wrapper.className = 'biggy-operator-field';
    const caption = document.createElement('span');
    caption.textContent = label;
    const input = type === 'textarea' ? document.createElement('textarea') : document.createElement('input');
    input.name = name;
    if (type !== 'textarea') input.type = type;
    if (type === 'email') input.multiple = true;
    input.value = value || '';
    if (['to', 'subject', 'summary', 'start', 'end'].includes(name)) input.required = true;
    wrapper.append(caption, input);
    return wrapper;
  }

  function operatorFormStatus(form, text, state = '') {
    let status = form.querySelector('.biggy-operator-form-status');
    if (!status) {
      status = document.createElement('div');
      status.className = 'biggy-operator-form-status';
      form.appendChild(status);
    }
    status.className = `biggy-operator-form-status${state ? ` is-${state}` : ''}`;
    status.textContent = text || '';
  }

  function phoneNumberValue(form) {
    return String(new FormData(form).get('to') || '').trim();
  }

  function setPhoneDestination(forms, number) {
    forms.forEach((form) => {
      const input = form && form.querySelector('[name="to"]');
      if (input) input.value = String(number || '');
    });
  }

  function openPhoneContactCard(panel, label, contacts, forms) {
    const primaryView = Array.from(panel.childNodes);
    panel.replaceChildren();

    const card = document.createElement('section');
    card.className = 'biggy-phone-contact-card';
    card.setAttribute('aria-label', `${label} contacts`);
    const chrome = document.createElement('div');
    chrome.className = 'biggy-phone-contact-card-chrome';
    const title = operatorHeading(`${label} contacts`);
    const close = operatorButton('‹ Back to Phone');
    close.classList.add('biggy-phone-contact-card-close');
    close.setAttribute('aria-label', `Close ${label} contacts and return to Phone`);
    const restorePhone = () => panel.replaceChildren(...primaryView);
    close.addEventListener('click', restorePhone);
    chrome.append(title, close);
    card.appendChild(chrome);

    const list = document.createElement('div');
    list.className = 'biggy-phone-contact-card-list';
    if (!contacts.length) {
      const empty = document.createElement('div');
      empty.className = 'biggy-operator-form-status is-muted';
      empty.textContent = `No ${label} contacts configured.`;
      list.appendChild(empty);
    } else {
      contacts.forEach((contact) => {
        const choice = operatorButton(String(contact.name || contact.number || 'Contact'));
        choice.type = 'button';
        choice.title = String(contact.number || '');
        choice.addEventListener('click', () => {
          setPhoneDestination(forms, contact.number);
          restorePhone();
          const target = forms[0] && forms[0].querySelector('[name="to"]');
          if (target) target.focus();
        });
        list.appendChild(choice);
      });
    }
    card.appendChild(list);
    panel.appendChild(card);
  }

  function renderPhoneContacts(panel, phone, forms) {
    panel.appendChild(operatorHeading('Contacts'));
    const groups = phone.contacts && typeof phone.contacts === 'object' ? phone.contacts : {};
    const wrap = document.createElement('div');
    wrap.className = 'biggy-operator-form biggy-phone-contacts';
    const actions = document.createElement('div');
    actions.className = 'biggy-operator-actions biggy-phone-contact-launchers';

    ['EGS', 'Personal'].forEach((label) => {
      const contacts = Array.isArray(groups[label]) ? groups[label] : [];
      const button = operatorButton(label.toUpperCase(), label === 'EGS' ? 'primary' : '');
      button.type = 'button';
      button.setAttribute('aria-label', `Open ${label} contacts`);
      button.addEventListener('click', () => openPhoneContactCard(panel, label, contacts, forms));
      actions.appendChild(button);
    });
    wrap.appendChild(actions);
    panel.appendChild(wrap);
  }

  function phoneLineField(phone, kind) {
    // Which number the text or call leaves from. Never switched silently by the server.
    const lines = phone.lines && typeof phone.lines === 'object' ? phone.lines : {};
    const label = document.createElement('label');
    label.className = 'biggy-operator-field biggy-phone-line-field';
    const caption = document.createElement('span');
    caption.textContent = kind === 'sms' ? 'Send from' : 'Call from';
    const select = document.createElement('select');
    select.name = 'line';
    [['rick', 'My number (this phone)'], ['biggy', "Biggy's number"]].forEach(([value, text]) => {
      const info = lines[value] || {};
      const ready = Boolean(kind === 'sms' ? info.sms_ready : info.voice_ready);
      const option = document.createElement('option');
      option.value = value;
      option.textContent = ready ? text : `${text} — unavailable`;
      option.disabled = !ready;
      select.appendChild(option);
    });
    const first = Array.from(select.options).find((option) => !option.disabled);
    if (first) select.value = first.value;
    label.appendChild(caption);
    label.appendChild(select);
    return label;
  }

  function phoneLineName(line) {
    return line === 'biggy' ? "Biggy's number" : 'your own number';
  }

  function renderPhoneHistory(panel, items) {
    panel.appendChild(operatorHeading('Recent calls and messages'));
    if (!items.length) {
      appendOperatorRow(panel, 'No recent phone activity.', 'Calls and texts from either number will appear here.', 'muted');
      return;
    }
    items.slice(0, 20).forEach((item) => {
      const kind = String(item.kind || '').toUpperCase();
      const direction = String(item.direction || '').replace(/-/g, ' ').toUpperCase();
      const peer = String(item.direction || '').startsWith('inbound') ? item.from : item.to;
      const detail = item.kind === 'sms'
        ? String(item.body || '').slice(0, 180)
        : `${String(item.status || '')}${item.duration ? ` · ${item.duration}s` : ''}`;
      appendOperatorRow(panel, `${kind} · ${direction} · ${String(peer || 'unknown')}`, `${String(item.date || '')}${detail ? ` · ${detail}` : ''}`, 'ready');
    });
  }

  async function renderPhoneWorkspace(panel, dlg, phone) {
    clearOperatorPanel(panel);
    panel.appendChild(operatorHeading(String(phone.device_label || 'Phone')));
    const deviceControls = operatorButton('Device apps and screen → planner', '');
    deviceControls.type = 'button';
    deviceControls.addEventListener('click', () => {
      deviceControls.disabled = true;
      const frame = document.createElement('iframe');
      frame.title = 'Phone device and planner';
      frame.src = '/static/office-planner/index.html?phone=1';
      frame.style.cssText = 'width:100%;height:65vh;min-height:450px;border:0';
      deviceControls.after(frame);
    });
    panel.appendChild(deviceControls);

    const state = String(phone.state || 'disconnected');
    const lines = phone.lines && typeof phone.lines === 'object' ? phone.lines : {};
    const mine = lines.rick || {};
    const his = lines.biggy || {};
    const mineReady = Boolean(mine.sms_ready || mine.voice_ready);
    appendOperatorRow(
      panel,
      `My number · ${String(phone.device_label || 'Phone')} · ${String(phone.carrier || 'Verizon')}`,
      mineReady
        ? 'Linked. Calls and texts go out on the phone itself, from your own number.'
        : `Not reachable. ${String(mine.detail || 'Plug the phone in or put it on the same Wi-Fi.')}`,
      mineReady ? 'ready' : 'warning',
    );
    const hisReady = Boolean(his.sms_ready || his.voice_ready);
    const hisDetail = String(his.detail || '');
    appendOperatorRow(
      panel,
      "Biggy's number",
      hisReady
        ? `Ready for ${[his.sms_ready ? 'texts' : '', his.voice_ready ? 'calls' : ''].filter(Boolean).join(' and ')}. People see Biggy's number, not yours.${hisDetail && hisDetail !== 'ready' ? ` ${hisDetail}` : ''}`
        : (hisDetail || "Biggy's line is not configured."),
      hisReady ? 'ready' : 'warning',
    );
    if (!phone.connected) {
      const missing = Array.isArray(phone.missing) ? phone.missing.join(', ') : '';
      appendOperatorRow(panel, 'Phone setup required.', missing || `Add the profile-local configuration at ${String(phone.config_path_hint || '~/.hermes/profiles/biggy/biggy-phone.json')}.`, 'warning');
    }

    const conversation = phone.conversation || {};
    if (conversation.configured) {
      panel.appendChild(operatorHeading('Talk with Biggy'));
      const talk = operatorButton('Have Biggy call my cell', 'primary');
      talk.type = 'button';
      talk.disabled = !conversation.voice_enabled;
      talk.addEventListener('click', async () => {
        if (!window.confirm('Have Biggy call your configured cell using Austin’s voice?')) return;
        talk.disabled = true;
        try {
          await operatorFetch('/api/biggy/phone/call/start', { method: 'POST', body: { mode: 'biggy', confirmed: true } });
          operatorFormStatus(panel, 'Biggy is calling your cell.', 'ready');
        } catch (error) {
          operatorFormStatus(panel, String(error.message || 'Call status is uncertain. Check your phone before retrying.'), 'warning');
        }
        talk.disabled = !conversation.voice_enabled;
      });
      panel.appendChild(talk);
      appendOperatorRow(panel, 'Biggy text conversations', conversation.sms_enabled ? 'Review replies below before sending.' : 'Carrier approval is pending. Incoming requests and reply drafts can be reviewed here; sending remains disabled.', conversation.sms_enabled ? 'ready' : 'warning');
      const reviewAction = (label, item, action, question, disabled) => {
        const button = operatorButton(label, '');
        button.type = 'button';
        button.disabled = Boolean(disabled);
        button.addEventListener('click', async () => {
          if (!window.confirm(question)) return;
          button.disabled = true;
          try {
            await operatorFetch('/api/biggy/phone/conversation/review', { method: 'POST', body: { action, id: item.id, confirmed: true } });
            await refreshOperatorPanel(dlg, 'phone');
          } catch (error) {
            operatorFormStatus(panel, String(error.message || 'Review action failed.'), 'warning');
            button.disabled = Boolean(disabled);
          }
        });
        panel.appendChild(button);
      };
      (conversation.pending_consent || []).slice(0, 30).forEach((item) => {
        appendOperatorRow(panel, `Permission request · ${String(item.name || item.phone)}`, String(item.phone || ''), 'warning');
        reviewAction('Confirm verified permission', item, 'verify', `Confirm you have verified that ${item.phone} belongs to this recipient and they consent to Biggy messages.`, false);
      });
      (conversation.drafts || []).slice(0, 30).forEach((item) => {
        appendOperatorRow(panel, `Reply draft · ${String(item.phone || '')}`, String(item.reply || ''), 'ready');
        reviewAction('Approve and send reply', item, 'send', `Send this reply to ${item.phone}?\n\n${item.reply}`, !conversation.sms_enabled);
      });
    }

    const sms = document.createElement('form');
    sms.className = 'biggy-operator-form biggy-phone-sms-form';
    sms.appendChild(operatorHeading('Text message'));
    sms.appendChild(operatorField('Mobile number', 'to', 'tel'));
    sms.appendChild(operatorField('Message', 'body', 'textarea'));
    if (phone.lines) sms.appendChild(phoneLineField(phone, 'sms'));
    const smsActions = document.createElement('div');
    smsActions.className = 'biggy-operator-actions';
    const send = operatorButton('Review and send', 'primary');
    send.type = 'submit';
    send.disabled = !phone.sms_ready;
    smsActions.appendChild(send);
    sms.appendChild(smsActions);
    sms.addEventListener('submit', async (event) => {
      event.preventDefault();
      const data = new FormData(sms);
      const to = phoneNumberValue(sms);
      const body = String(data.get('body') || '').trim();
      if (!to || !body) return operatorFormStatus(sms, 'A mobile number and message are required.', 'warning');
      const line = String(data.get('line') || '');
      if (!window.confirm(`Send this text to ${to}${line ? ` from ${phoneLineName(line)}` : ''}?\n\n${body}`)) return;
      send.disabled = true;
      operatorFormStatus(sms, 'Sending text…', 'loading');
      try {
        const result = await operatorFetch('/api/biggy/phone/sms/send', { method: 'POST', body: line ? { to, body, line, confirmed: true } : { to, body, confirmed: true } });
        sms.reset();
        if (line) sms.elements.line.value = line;
        operatorFormStatus(
          sms,
          String(result.detail || `Text ${String(result.status || 'sent')}.`),
          result.status === 'uncertain' ? 'warning' : 'ready',
        );
        window.setTimeout(() => refreshOperatorPanel(dlg, 'phone'), 900);
      } catch (error) {
        operatorFormStatus(sms, String(error && error.message || 'Text failed.'), 'warning');
        send.disabled = !phone.sms_ready;
      }
    });
    panel.appendChild(sms);

    const call = document.createElement('form');
    call.className = 'biggy-operator-form biggy-phone-call-form';
    call.appendChild(operatorHeading('Voice call'));
    call.appendChild(operatorField('Mobile number', 'to', 'tel'));
    if (phone.lines) call.appendChild(phoneLineField(phone, 'call'));
    const callActions = document.createElement('div');
    callActions.className = 'biggy-operator-actions';
    const dial = operatorButton('Review and call', 'primary');
    dial.type = 'submit';
    dial.disabled = !phone.voice_ready;
    callActions.appendChild(dial);
    call.appendChild(callActions);
    if (phone.connected && !phone.voice_ready) operatorFormStatus(call, 'No line can place a call right now. Link the phone, or add the HTTPS TwiML URL for Biggy\'s number.', 'warning');
    call.addEventListener('submit', async (event) => {
      event.preventDefault();
      const to = phoneNumberValue(call);
      if (!to) return operatorFormStatus(call, 'A mobile number is required.', 'warning');
      const line = String(new FormData(call).get('line') || '');
      if (!window.confirm(line ? `Call ${to} from ${phoneLineName(line)}?` : `Call ${to} through Biggy Phone?`)) return;
      dial.disabled = true;
      operatorFormStatus(call, 'Starting call…', 'loading');
      try {
        const result = await operatorFetch('/api/biggy/phone/call/start', { method: 'POST', body: line ? { to, line, confirmed: true } : { to, confirmed: true } });
        operatorFormStatus(call, String(result.detail || `Call ${String(result.status || 'queued')} through the Twilio voice bridge.`), 'ready');
        window.setTimeout(() => refreshOperatorPanel(dlg, 'phone'), 900);
      } catch (error) {
        operatorFormStatus(call, String(error && error.message || 'Call failed.'), 'warning');
        dial.disabled = !phone.voice_ready;
      }
    });
    panel.appendChild(call);

    renderPhoneContacts(panel, phone, [sms, call]);

    if (phone.history_ready) {
      try {
        const history = await operatorFetch('/api/biggy/phone/history?limit=20');
        if (dlg.getAttribute('data-active-category') !== 'phone') return;
        renderPhoneHistory(panel, Array.isArray(history.items) ? history.items : []);
      } catch (error) {
        appendOperatorRow(panel, 'Phone history unavailable.', String(error && error.message || 'Unable to load recent calls and messages.'), 'warning');
      }
    } else {
      renderPhoneHistory(panel, []);
    }
  }

  function localDateTimeValue(value) {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    const pad = (number) => String(number).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function calendarLocalDate(value) {
    const text = String(value || '');
    if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return new Date(`${text}T00:00:00`);
    return new Date(text);
  }

  function calendarDateKey(value) {
    const date = value instanceof Date ? value : calendarLocalDate(value);
    if (Number.isNaN(date.getTime())) return '';
    const pad = (number) => String(number).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }

  function calendarWorkspaceState(dlg) {
    if (!dlg.__biggyCalendarState) {
      dlg.__biggyCalendarState = {
        view: 'month',
        cursor: calendarDateKey(new Date()),
        calendarIds: ['primary'],
        overlaysUserModified: false,
      };
    }
    return dlg.__biggyCalendarState;
  }

  function resetCalendarOverlayDefaults(dlg) {
    const state = calendarWorkspaceState(dlg);
    state.calendarIds = ['primary'];
    state.overlaysUserModified = false;
  }

  function calendarSourceIds(calendar) {
    const sources = Array.isArray(calendar && calendar.calendar_sources) ? calendar.calendar_sources : [];
    const ids = sources.map((source) => String(source && source.id || '').trim()).filter(Boolean);
    return ids.length ? Array.from(new Set(ids)) : ['primary'];
  }

  function syncCalendarOverlayDefaults(dlg, calendar) {
    const state = calendarWorkspaceState(dlg);
    if (state.overlaysUserModified) return false;
    const allIds = calendarSourceIds(calendar);
    const current = Array.isArray(state.calendarIds) ? state.calendarIds.map(String) : [];
    const same = current.length === allIds.length && allIds.every((id) => current.includes(id));
    if (same) return false;
    state.calendarIds = allIds;
    return true;
  }

  function calendarConflictEventKey(event) {
    if (!event || typeof event !== 'object') return '';
    const id = String(event.id || '').trim();
    if (id) return `id:${id}`;
    return `event:${String(event.start || '').trim()}|${String(event.end || '').trim()}|${String(event.summary || '').trim().toLowerCase()}`;
  }

  function clearCalendarConflictHighlight(dlg) {
    if (!dlg) return;
    dlg.__biggyCalendarConflict = null;
  }

  function setCalendarConflictEvidence(dlg, evidence) {
    if (!dlg) return false;
    const events = Array.isArray(evidence && evidence.events) ? evidence.events.filter(Boolean) : [];
    const count = Math.max(0, Number(evidence && evidence.event_count) || events.length);
    if (!count) {
      clearCalendarConflictHighlight(dlg);
      return false;
    }
    const keys = new Set(events.map(calendarConflictEventKey).filter(Boolean));
    dlg.__biggyCalendarConflict = { count, keys, events };
    const firstStart = events.map((event) => event && event.start).find(Boolean);
    if (firstStart) calendarWorkspaceState(dlg).cursor = calendarDateKey(firstStart);
    return true;
  }

  function isCalendarConflictEvent(dlg, event) {
    const conflict = dlg && dlg.__biggyCalendarConflict;
    if (!conflict || !conflict.keys || !conflict.keys.size) return false;
    return conflict.keys.has(calendarConflictEventKey(event));
  }

  function calendarRequestWindow(state) {
    const cursor = calendarLocalDate(state.cursor);
    cursor.setHours(0, 0, 0, 0);
    let start = new Date(cursor);
    let end = new Date(cursor);
    if (state.view === 'day') {
      end.setDate(end.getDate() + 1);
    } else {
      start = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
      start.setDate(start.getDate() - start.getDay());
      end = new Date(start);
      end.setDate(end.getDate() + 42);
    }
    return { start, end };
  }

  function calendarRequestUrl(state) {
    const range = calendarRequestWindow(state);
    const query = new URLSearchParams({ start: range.start.toISOString(), end: range.end.toISOString() });
    (state.calendarIds.length ? state.calendarIds : ['primary']).forEach((id) => query.append('calendar_id', id));
    return `/api/biggy/pa/calendar?${query.toString()}`;
  }

  function calendarPayload(form, original, context, allDay, editing) {
    const data = new FormData(form);
    const raw = (name) => String(data.get(name) || '');
    const changed = (name) => !editing || raw(name) !== original[name];
    const fields = {};
    for (const name of ['summary', 'location', 'description']) if (changed(name)) fields[name] = raw(name).trim();
    if (!changed('start') && !changed('end')) return fields;
    if (allDay) {
      fields.start = raw('start'); fields.end = raw('end'); fields.all_day = true;
      return fields;
    }
    const zone = editing ? (context.event?.start?.timeZone || context.calendar?.timezone) : Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (!zone) throw new Error('Event timezone unavailable. Reopen the current event.');
    const zoned = (value) => {
      const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'}).formatToParts(value).filter(p => p.type !== 'literal').map(p => [p.type, p.value]));
      const ms = value.getMilliseconds();
      const offset = Math.round((Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second, ms) - value.getTime()) / 60000);
      const suffix = (offset < 0 ? '-' : '+') + String(Math.floor(Math.abs(offset) / 60)).padStart(2, '0') + ':' + String(Math.abs(offset) % 60).padStart(2, '0');
      return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:${parts.second}${ms ? '.' + String(ms).padStart(3, '0') : ''}${suffix}`;
    };
    const timed = (name) => {
      if (editing && !changed(name)) return zoned(new Date(context.event[name].dateTime));
      const value = new Date(raw(name));
      if (Number.isNaN(value.getTime()) || localDateTimeValue(value.toISOString()) !== raw(name)) throw new Error('Choose an existing local date and time.');
      return zoned(value);
    };
    fields.start = timed('start'); fields.end = timed('end'); fields.timezone = zone;
    if (new Date(fields.end) <= new Date(fields.start)) throw new Error('End must be after start.');
    return fields;
  }

  function appendCalendarForm(panel, dlg, event = null, defaults = null) {
    const editing = !!(event && event.id);
    const seed = event || defaults || {};
    const allDay = editing && /^\d{4}-\d{2}-\d{2}$/.test(String(event.start || '')) && /^\d{4}-\d{2}-\d{2}$/.test(String(event.end || ''));
    const target = editing ? String(event.calendar_id || '') : 'primary';
    const query = new URLSearchParams({calendar_id: target});
    if (editing) query.set('event_id', String(event.id));
    // Capture the version when the form opens, never refresh its etag at Save.
    const openedContext = operatorFetch('/api/biggy/pa/calendar-context?' + query).then((context) => {
      if (!context.ok || !context.expected) throw new Error('Current calendar context unavailable.');
      if (editing) {
        const current = context.event;
        for (const key of ['summary', 'location', 'description']) if (String(current?.[key] || '') !== String(event[key] || '')) throw new Error('Event changed before editing. Reopen the current event.');
        for (const key of ['start', 'end']) {
          const actual = current?.[key]?.dateTime || current?.[key]?.date;
          if (!actual || (actual !== event[key] && new Date(actual).getTime() !== new Date(event[key]).getTime())) throw new Error('Event time changed before editing. Reopen the current event.');
        }
      }
      return context;
    }).catch((error) => ({error}));
    let operation = null;
    const form = document.createElement('form');
    form.className = 'biggy-operator-form biggy-calendar-form';
    form.appendChild(operatorHeading(editing ? 'Edit event' : 'Add event'));
    form.appendChild(operatorField('Title', 'summary', 'text', seed.summary));
    const times = document.createElement('div');
    times.className = 'biggy-operator-form-grid';
    times.appendChild(operatorField('Start', 'start', allDay ? 'date' : 'datetime-local', allDay ? seed.start : localDateTimeValue(seed.start)));
    times.appendChild(operatorField(allDay ? 'End (exclusive)' : 'End', 'end', allDay ? 'date' : 'datetime-local', allDay ? seed.end : localDateTimeValue(seed.end)));
    form.appendChild(times);
    form.appendChild(operatorField('Location', 'location', 'text', seed.location));
    form.appendChild(operatorField('Notes', 'description', 'textarea', seed.description));
    const original = Object.fromEntries(new FormData(form));
    const actions = document.createElement('div');
    actions.className = 'biggy-operator-actions';
    const save = operatorButton(editing ? 'Save changes' : 'Add to calendar', 'primary');
    save.type = 'submit';
    actions.appendChild(save);
    const cancel = operatorButton('Cancel');
    cancel.addEventListener('click', () => refreshOperatorPanel(dlg, 'calendar'));
    actions.appendChild(cancel);
    form.appendChild(actions);
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      save.disabled = true;
      operatorFormStatus(form, editing ? 'Saving event…' : 'Creating event…', 'loading');
      try {
        const context = await openedContext;
        if (context.error) throw context.error;
        const fields = calendarPayload(form, original, context, allDay, editing);
        if (!Object.keys(fields).length) { operatorFormStatus(form, 'No changes to save.', 'ready'); save.disabled = false; return; }
        if (operation && JSON.stringify(operation.fields) !== JSON.stringify(fields)) throw new Error('An earlier save may exist. Reopen the calendar and check it before a different edit.');
        const checking = !!operation;
        if (!operation) operation = {schema: 'biggy-calendar-write-v1', operation_id: crypto.randomUUID(), expected: context.expected, fields, mode: 'save'};
        const result = await operatorFetch(editing ? '/api/biggy/pa/calendar/update' : '/api/biggy/pa/calendar/create', { method: 'POST', body: {...operation, mode: checking ? 'check' : 'save'} });
        if (!result.ok) throw new Error(result.error || 'Save not verified. Check the same operation; nothing will be resent.');
        await refreshOperatorPanel(dlg, 'calendar');
      } catch (error) {
        operatorFormStatus(form, String(error && error.message || 'Calendar action failed.'), 'warning');
        save.disabled = false;
      }
    });
    panel.appendChild(form);
  }

  function calendarEventLabel(event, includeDate = false) {
    const start = calendarLocalDate(event.start);
    if (Number.isNaN(start.getTime())) return String(event.summary || '(no title)');
    const isAllDay = /^\d{4}-\d{2}-\d{2}$/.test(String(event.start || ''));
    const time = isAllDay ? 'ALL DAY' : start.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    const date = includeDate ? `${start.toLocaleDateString([], { month: 'short', day: 'numeric' })} · ` : '';
    return `${date}${time} · ${String(event.summary || '(no title)')}`;
  }

  function calendarEventEditor(panel, dlg, event, writeReady) {
    if (!writeReady || !event.editable || !event.id) return;
    clearOperatorPanel(panel);
    panel.appendChild(operatorHeading('Calendar'));
    appendCalendarForm(panel, dlg, event);
    const actions = document.createElement('div');
    actions.className = 'biggy-operator-actions';
    const remove = operatorButton('Delete event', 'danger');
    actions.appendChild(remove);
    panel.appendChild(actions);
    remove.addEventListener('click', async () => {
      if (!window.confirm(`Delete “${String(event.summary || 'this event')}” from your calendar?`)) return;
      remove.disabled = true;
      try {
        await operatorFetch('/api/biggy/pa/calendar/delete', { method: 'POST', body: { event_id: event.id, confirmed: true } });
        await refreshOperatorPanel(dlg, 'calendar');
      } catch (error) {
        operatorMessage(panel, String(error && error.message || 'Delete failed.'), 'warning');
      }
    });
  }

  function googleReconnectButton(panel, dlg) {
    // One Google sign-in covers Mail, Calendar, Contacts and YouTube. Used when it is missing, and when it needs one more permission.
    const reconnect = operatorButton('Reconnect Google', 'primary');
    reconnect.addEventListener('click', async () => {
      reconnect.disabled = true;
      try {
        const started = await operatorFetch('/api/biggy/pa/google/reconnect');
        window.open(String(started.auth_url || ''), '_blank', 'noopener,noreferrer');
        const code = typeof showPromptDialog === 'function' ? await showPromptDialog({
          title: 'Complete Google reconnect',
          message: 'Approve Biggy in the Google window. If localhost:1 is blocked, copy the complete URL from that page\'s address bar and paste it here.',
          placeholder: 'Authorization callback URL or code',
          confirmLabel: 'Reconnect',
        }) : '';
        if (!code) { reconnect.disabled = false; return; }
        await operatorFetch('/api/biggy/pa/google/reconnect/complete', { method: 'POST', body: { code } });
        await refreshOperatorPanel(dlg, 'calendar');
      } catch (error) {
        appendOperatorRow(panel, 'Google reconnect failed.', String(error && error.message || 'Try again.'), 'warning');
        reconnect.disabled = false;
      }
    });
    return reconnect;
  }

  function renderCalendarWorkspace(panel, dlg, calendar) {
    const state = calendarWorkspaceState(dlg);
    clearOperatorPanel(panel);
    panel.classList.add('biggy-calendar-workspace');
    panel.appendChild(operatorHeading('Google Calendar'));

    const conflict = dlg.__biggyCalendarConflict;
    if (conflict && conflict.count > 0) {
      const banner = document.createElement('div');
      banner.className = 'biggy-calendar-conflict-banner';
      banner.textContent = `${conflict.count} SCHEDULE CONFLICT${conflict.count === 1 ? '' : 'S'} FOUND`;
      panel.appendChild(banner);
    }

    if (calendar.operational_state) appendOperatorRow(panel, `Google: ${calendar.operational_state.replaceAll('_', ' ')}`, 'Configuration alone does not verify connectivity or write permission.', 'muted');
    if (!calendar.connected) {
      appendOperatorRow(panel, 'Biggy needs to reconnect to Google.', calendar.oauth_ready ? 'The saved Google approval expired or was revoked.' : 'Biggy needs its profile-scoped Google OAuth connection.', 'warning');
      if (calendar.oauth_ready) panel.appendChild(googleReconnectButton(panel, dlg));
      return;
    }
    const permissionUpgrade = Array.isArray(calendar.permission_upgrade) ? calendar.permission_upgrade.map(String).filter(Boolean) : [];
    if (permissionUpgrade.length && calendar.oauth_ready) {
      appendOperatorRow(panel, 'Google sign-in needs one more approval.', `Reconnect once so Biggy can ${permissionUpgrade.join(', ')}. Mail, Calendar and Contacts keep working until you do.`, 'warning');
      panel.appendChild(googleReconnectButton(panel, dlg));
    }

    const toolbar = document.createElement('div');
    toolbar.className = 'biggy-calendar-toolbar';
    const previous = operatorButton('‹');
    previous.setAttribute('aria-label', 'Previous calendar period');
    const today = operatorButton('Today');
    const next = operatorButton('›');
    next.setAttribute('aria-label', 'Next calendar period');
    const picker = document.createElement('input');
    picker.className = 'biggy-calendar-picker';
    picker.type = state.view === 'day' ? 'date' : 'month';
    picker.value = state.view === 'day' ? state.cursor : state.cursor.slice(0, 7);
    const dayView = operatorButton('Day', state.view === 'day' ? 'primary' : '');
    const monthView = operatorButton('Month', state.view === 'month' ? 'primary' : '');
    const add = operatorButton('Add event', 'primary');
    toolbar.append(previous, today, next, picker, dayView, monthView, add);
    panel.appendChild(toolbar);

    const shift = (amount) => {
      const cursor = calendarLocalDate(state.cursor);
      if (state.view === 'day') cursor.setDate(cursor.getDate() + amount);
      else cursor.setMonth(cursor.getMonth() + amount, 1);
      state.cursor = calendarDateKey(cursor);
      refreshOperatorPanel(dlg, 'calendar');
    };
    previous.addEventListener('click', () => shift(-1));
    next.addEventListener('click', () => shift(1));
    today.addEventListener('click', () => { state.cursor = calendarDateKey(new Date()); refreshOperatorPanel(dlg, 'calendar'); });
    picker.addEventListener('change', () => {
      state.cursor = state.view === 'day' ? picker.value : `${picker.value}-01`;
      refreshOperatorPanel(dlg, 'calendar');
    });
    dayView.addEventListener('click', () => { state.view = 'day'; refreshOperatorPanel(dlg, 'calendar'); });
    monthView.addEventListener('click', () => { state.view = 'month'; refreshOperatorPanel(dlg, 'calendar'); });
    add.addEventListener('click', () => {
      const start = calendarLocalDate(state.cursor);
      start.setHours(9, 0, 0, 0);
      const end = new Date(start);
      end.setHours(10, 0, 0, 0);
      clearOperatorPanel(panel);
      panel.appendChild(operatorHeading('Calendar'));
      appendCalendarForm(panel, dlg, null, { start: start.toISOString(), end: end.toISOString() });
    });

    if (!calendar.write_ready) appendOperatorRow(panel, 'Calendar is currently read-only.', 'Reconnect Google once to enable event creation, editing, and deletion.', 'warning');
    if (calendar.error) appendOperatorRow(panel, 'Calendar refresh failed.', String(calendar.error), 'warning');

    const sourceBar = document.createElement('div');
    sourceBar.className = 'biggy-calendar-sources';
    const sourceTitle = document.createElement('span');
    sourceTitle.className = 'biggy-calendar-sources-title';
    sourceTitle.textContent = 'CALENDAR OVERLAYS';
    sourceBar.appendChild(sourceTitle);
    const sources = Array.isArray(calendar.calendar_sources) ? calendar.calendar_sources : [];
    sources.forEach((source) => {
      const label = document.createElement('label');
      label.className = 'biggy-calendar-source';
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = state.calendarIds.includes(String(source.id));
      check.disabled = !!source.primary;
      const swatch = document.createElement('span');
      swatch.className = 'biggy-calendar-source-swatch';
      swatch.style.backgroundColor = String(source.background_color || '#34d399');
      const name = document.createElement('span');
      name.textContent = String(source.summary || source.id || 'Calendar');
      label.append(check, swatch, name);
      sourceBar.appendChild(label);
      check.addEventListener('change', () => {
        const id = String(source.id || '');
        state.overlaysUserModified = true;
        state.calendarIds = check.checked ? Array.from(new Set([...state.calendarIds, id])) : state.calendarIds.filter((item) => item !== id);
        refreshOperatorPanel(dlg, 'calendar');
      });
    });
    const manage = document.createElement('a');
    manage.className = 'biggy-calendar-manage';
    manage.href = 'https://calendar.google.com/calendar/u/0/r/settings/addbyurl';
    manage.target = '_blank';
    manage.rel = 'noopener noreferrer';
    manage.textContent = 'Add / manage Google calendars ↗';
    sourceBar.appendChild(manage);
    panel.appendChild(sourceBar);
    if (calendar.overlay_error) {
      const warning = document.createElement('div');
      warning.className = 'biggy-calendar-overlay-warning';
      warning.textContent = String(calendar.overlay_error);
      panel.appendChild(warning);
    }

    const events = Array.isArray(calendar.events) ? calendar.events : [];
    if (state.view === 'day') {
      const day = document.createElement('section');
      day.className = 'biggy-calendar-day';
      const heading = document.createElement('div');
      heading.className = 'biggy-calendar-date-heading';
      heading.textContent = calendarLocalDate(state.cursor).toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' });
      day.appendChild(heading);
      const selected = events.filter((event) => calendarDateKey(event.start) === state.cursor);
      if (!selected.length) appendOperatorRow(day, 'No events scheduled.', 'This day is clear.', 'ready');
      selected.forEach((event) => {
        const row = appendOperatorRow(day, calendarEventLabel(event), `${String(event.calendar_summary || '')}${event.location ? ` · ${event.location}` : ''}`, 'ready');
        if (isCalendarConflictEvent(dlg, event)) row.classList.add('is-calendar-conflict');
        if (event.editable && calendar.write_ready) {
          row.classList.add('is-actionable');
          row.addEventListener('click', () => calendarEventEditor(panel, dlg, event, calendar.write_ready));
        }
      });
      panel.appendChild(day);
      return;
    }

    const range = calendarRequestWindow(state);
    const grid = document.createElement('div');
    grid.className = 'biggy-calendar-month';
    ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].forEach((name) => {
      const weekday = document.createElement('div');
      weekday.className = 'biggy-calendar-weekday';
      weekday.textContent = name;
      grid.appendChild(weekday);
    });
    for (let offset = 0; offset < 42; offset += 1) {
      const date = new Date(range.start);
      date.setDate(date.getDate() + offset);
      const key = calendarDateKey(date);
      const cell = document.createElement('div');
      cell.className = 'biggy-calendar-cell';
      if (date.getMonth() !== calendarLocalDate(state.cursor).getMonth()) cell.classList.add('is-adjacent');
      if (key === calendarDateKey(new Date())) cell.classList.add('is-today');
      const number = document.createElement('button');
      number.type = 'button';
      number.className = 'biggy-calendar-day-number';
      number.textContent = String(date.getDate());
      number.addEventListener('click', () => { state.cursor = key; state.view = 'day'; refreshOperatorPanel(dlg, 'calendar'); });
      cell.appendChild(number);
      events.filter((event) => calendarDateKey(event.start) === key).slice(0, 4).forEach((event) => {
        const chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'biggy-calendar-event';
        chip.textContent = calendarEventLabel(event);
        chip.title = `${String(event.summary || '')}${event.location ? ` · ${event.location}` : ''}`;
        chip.style.borderLeftColor = String(event.calendar_color || '#34d399');
        if (isCalendarConflictEvent(dlg, event)) {
          chip.classList.add('is-calendar-conflict');
          chip.setAttribute('aria-label', `Schedule conflict: ${calendarEventLabel(event, true)}`);
        }
        chip.addEventListener('click', () => {
          if (event.editable && calendar.write_ready) calendarEventEditor(panel, dlg, event, calendar.write_ready);
          else if (event.url) window.open(event.url, '_blank', 'noopener');
        });
        cell.appendChild(chip);
      });
      grid.appendChild(cell);
    }
    panel.appendChild(grid);
  }

  function notesPanelIsCurrent(dlg) {
    return dlg && dlg.getAttribute('data-active-category') === 'notes';
  }

  function appendNotesResult(panel, dlg, note) {
    const row = appendOperatorRow(
      panel,
      String(note && note.title || 'Untitled note'),
      String(note && (note.snippet || note.updated_time) || ''),
      'ready',
    );
    row.classList.add('is-actionable');
    row.setAttribute('role', 'button');
    row.setAttribute('tabindex', '0');
    row.setAttribute('aria-label', `Open note ${String(note && note.title || 'Untitled note')}`);
    const open = async () => {
      if (row.classList.contains('is-loading')) return;
      row.classList.add('is-loading');
      try {
        const id = encodeURIComponent(String(note && note.id || ''));
        const result = await operatorFetch(`/api/notes/item?source=obsidian&id=${id}`);
        if (!notesPanelIsCurrent(dlg)) return;
        renderNotesEditor(panel, dlg, result.note || result);
      } catch (error) {
        row.classList.remove('is-loading');
        const detail = row.querySelector('.biggy-operator-row-detail');
        if (detail) detail.textContent = String(error && error.message || 'Unable to open note.');
        row.classList.add('is-warning');
      }
    };
    row.addEventListener('click', open);
    row.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      open();
    });
    return row;
  }

  function renderNotesEditor(panel, dlg, note = null) {
    if (!notesPanelIsCurrent(dlg)) return;
    clearOperatorPanel(panel);
    const editing = !!(note && note.id);
    panel.appendChild(operatorHeading(editing ? 'Edit note' : 'New note'));
    const form = document.createElement('form');
    form.className = 'biggy-operator-form biggy-notes-editor';
    form.setAttribute('data-testid', 'biggy-notes-editor');
    form.appendChild(operatorField('Title', 'title', 'text', note && note.title));
    form.appendChild(operatorField('Note', 'body', 'textarea', note && note.body));
    const actions = document.createElement('div');
    actions.className = 'biggy-operator-actions';
    const save = operatorButton('Save note', 'primary');
    save.type = 'submit';
    const back = operatorButton('Back to notes');
    actions.append(save, back);
    if (editing) {
      const remove = operatorButton('Delete note', 'danger');
      actions.appendChild(remove);
      remove.addEventListener('click', async () => {
        if (!window.confirm(`Delete “${String(note.title || 'this note')}”?`)) return;
        remove.disabled = true;
        operatorFormStatus(form, 'Deleting note…', 'loading');
        try {
          await operatorFetch('/api/notes/delete', {
            method: 'POST',
            body: { source: 'obsidian', id: String(note.id), confirmed: true },
          });
          await refreshOperatorPanel(dlg, 'notes', {notesLegacyReset: true});
        } catch (error) {
          remove.disabled = false;
          operatorFormStatus(form, String(error && error.message || 'Delete failed.'), 'warning');
        }
      });
    }
    form.appendChild(actions);
    back.addEventListener('click', () => refreshOperatorPanel(dlg, 'notes', {notesLegacyReset: true}));
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const data = new FormData(form);
      save.disabled = true;
      operatorFormStatus(form, editing ? 'Saving note…' : 'Creating note…', 'loading');
      try {
        const body = {
          source: 'obsidian',
          title: String(data.get('title') || '').trim(),
          body: String(data.get('body') || ''),
        };
        if (editing) body.id = String(note.id);
        const result = await operatorFetch(editing ? '/api/notes/update' : '/api/notes/create', { method: 'POST', body });
        if (!notesPanelIsCurrent(dlg)) return;
        renderNotesEditor(panel, dlg, result.note || result);
        const refreshed = panel.querySelector('.biggy-notes-editor');
        if (refreshed) operatorFormStatus(refreshed, 'Note saved.', 'ready');
      } catch (error) {
        save.disabled = false;
        operatorFormStatus(form, String(error && error.message || 'Save failed.'), 'warning');
      }
    });
    panel.appendChild(form);
  }

  function renderNotesWorkspace(panel, dlg, notes) {
    clearOperatorPanel(panel);
    panel.appendChild(operatorHeading('Notes'));
    if (!notes.enabled) {
      appendOperatorRow(panel, 'Notes source is not connected.', 'Enable the approved PLATO Obsidian vault to use this workspace.', 'warning');
      return;
    }
    const sources = Array.isArray(notes.sources) ? notes.sources : [];
    const obsidian = sources.find((source) => String(source.name || '').toLowerCase() === 'obsidian');
    if (!obsidian) {
      appendOperatorRow(panel, 'Obsidian vault is not connected.', String(notes.obsidian_error || 'Notes remain in the approved PLATO vault; no alternate source will be used.'), 'warning');
      return;
    }
    appendOperatorRow(panel, 'Obsidian vault ready.', `${String(obsidian.vault_name || 'Biggy Notes')} on PLATO is available.`, 'ready');
    const homeActions = document.createElement('div');
    homeActions.className = 'biggy-operator-actions biggy-notes-home-actions';
    const create = operatorButton('New note', 'primary');
    create.setAttribute('data-testid', 'biggy-notes-new');
    homeActions.appendChild(create);
    panel.appendChild(homeActions);
    create.addEventListener('click', () => renderNotesEditor(panel, dlg));

    const search = document.createElement('form');
    search.className = 'biggy-operator-form biggy-notes-search';
    search.setAttribute('data-testid', 'biggy-notes-search');
    search.appendChild(operatorHeading('Search notes'));
    search.appendChild(operatorField('Keywords', 'query', 'search'));
    const searchActions = document.createElement('div');
    searchActions.className = 'biggy-operator-actions';
    const submit = operatorButton('Search', 'primary');
    submit.type = 'submit';
    searchActions.appendChild(submit);
    search.appendChild(searchActions);
    panel.appendChild(search);

    const results = document.createElement('div');
    results.className = 'biggy-notes-results';
    results.setAttribute('data-testid', 'biggy-notes-results');
    panel.appendChild(results);
    search.addEventListener('submit', async (event) => {
      event.preventDefault();
      const query = String(new FormData(search).get('query') || '').trim();
      if (!query) {
        operatorFormStatus(search, 'Enter one or more search terms.', 'warning');
        return;
      }
      submit.disabled = true;
      operatorFormStatus(search, 'Searching Obsidian…', 'loading');
      results.replaceChildren();
      try {
        const found = await operatorFetch(`/api/notes/search?source=obsidian&q=${encodeURIComponent(query)}`);
        if (!notesPanelIsCurrent(dlg)) return;
        operatorFormStatus(search, '', '');
        results.appendChild(operatorHeading('Search results'));
        const items = Array.isArray(found.results) ? found.results : [];
        if (!items.length) appendOperatorRow(results, 'No matching notes.', 'Try another title or phrase.', 'muted');
        items.slice(0, 30).forEach((item) => appendNotesResult(results, dlg, item));
      } catch (error) {
        operatorFormStatus(search, String(error && error.message || 'Search failed.'), 'warning');
      } finally {
        submit.disabled = false;
      }
    });

    results.appendChild(operatorHeading('Recent notes'));
    const recent = Array.isArray(notes.recent_ai_notes) ? notes.recent_ai_notes.slice(0, 10) : [];
    if (!recent.length) appendOperatorRow(results, 'No recent notes returned.', 'Create a note or search the Obsidian vault.', 'muted');
    recent.forEach((note) => appendNotesResult(results, dlg, note));
  }

  async function refreshOperatorPanel(dlg, key, notesOptions = {}) {
    const panel = operatorPanel(dlg, key);
    if (!panel) return;
    const current = () => dlg.getAttribute('data-active-category') === key;
    if (key === 'notes') {
      try {
        const context = () => ({profile: String(S.activeProfile || S.session?.profile || ''), sessionId: String(S.session?.session_id || ''), epoch: dlg.__biggyNotesEpoch || 0});
        const requestedContext = JSON.stringify(context());
        const module = await import('/static/biggy-pa-notes.js?v=pa-notes-visual-v2');
        if (!current() || requestedContext !== JSON.stringify(context())) return;
        return await module.showNotes(panel, dlg, {
          context,
          isCurrent: () => current() && !dlg.hidden && !dlg.classList.contains('is-collapsed'), legacyRender: renderNotesWorkspace, legacyFetch: operatorFetch, resetLegacy: notesOptions.notesLegacyReset === true,
        });
      } catch (error) { if (current()) operatorMessage(panel, String(error.message || 'Notes unavailable'), 'warning'); }
      return;
    }
    operatorMessage(panel, 'Loading local status…', 'loading');
    try {
      if (key === 'planner') {
        if (!current()) return;
        clearOperatorPanel(panel);
        const frame = document.createElement('iframe');
        frame.title = 'Office planner';
        frame.src = '/static/office-planner/index.html';
        frame.style.cssText = 'display:block;width:100%;height:100%;min-height:0;border:0;border-radius:10px';
        panel.appendChild(frame);
        return;
      }
      if (key === 'mail') {
        const mailUI = await import('/static/biggy-pa-mail.js?v=email-subscriptions-v2');
        if (!current()) return;
        clearOperatorPanel(panel);
        const controller = mailUI.mountMail(panel, { isCurrent: current });
        await controller.refresh();
        return;
      }
      if (key === 'phone') {
        const phone = await operatorFetch('/api/biggy/phone/status');
        if (!current()) return;
        await renderPhoneWorkspace(panel, dlg, phone);
        return;
      }
      if (key === 'calendar') {
        const state = calendarWorkspaceState(dlg);
        let calendar = await operatorFetch(calendarRequestUrl(state));
        if (!current()) return;
        // Late-arriving calendarList rows: enable every listed overlay on initial open.
        if (syncCalendarOverlayDefaults(dlg, calendar)) {
          calendar = await operatorFetch(calendarRequestUrl(state));
          if (!current()) return;
        }
        renderCalendarWorkspace(panel, dlg, calendar);
        return;
      }
      if (key === 'tasks') {
        const board = await operatorFetch('/api/kanban/board?board=fleet-coordination');
        if (!current()) return;
        clearOperatorPanel(panel);
        panel.appendChild(operatorHeading('Fleet coordination'));
        const columns = Array.isArray(board.columns) ? board.columns : [];
        const active = columns.filter((column) => !['done', 'archived'].includes(String(column.name || '').toLowerCase()));
        let shown = 0;
        active.forEach((column) => {
          const tasks = Array.isArray(column.tasks) ? column.tasks : [];
          tasks.slice(0, 4).forEach((task) => {
            shown += 1;
            appendOperatorRow(
              panel,
              String(task.title || 'Untitled task'),
              `${String(column.name || 'unknown').toUpperCase()}${task.assignee ? ` · ${task.assignee}` : ''}`,
              column.status_supported === false || String(column.name || '').toLowerCase() === 'blocked' ? 'warning' : 'ready',
            );
          });
          if (tasks.length > 4) appendOperatorRow(
            panel,
            `${String(column.name || 'unknown').toUpperCase()}: ${tasks.length} tasks`,
            `Showing 4; ${tasks.length - 4} additional tasks are retained on the coordination board.`,
            'ready',
          );
        });
        if (!shown) appendOperatorRow(
          panel,
          board.projection_complete === true ? 'No open fleet tasks.' : 'No fleet tasks returned.',
          board.projection_complete === true ? 'The filtered coordination board has no open tasks.' : 'Count completeness is unavailable; this does not establish a clear board.',
          board.projection_complete === true ? 'ready' : 'warning',
        );
        return;
      }
      if (key === 'notes') {
        const notes = await operatorFetch('/api/notes/sources');
        if (!current()) return;
        renderNotesWorkspace(panel, dlg, notes);
        return;
      }
      if (key === 'alerts') {
        const [ingest, fleet] = await Promise.all([
          operatorFetch('/api/biggy/v6/world/status'),
          operatorFetch('/api/biggy/fleet/status'),
        ]);
        if (!current()) return;
        clearOperatorPanel(panel);
        panel.appendChild(operatorHeading('Operational alerts'));
        const ingestState = String(ingest.state || 'unknown').replace(/_/g, ' ');
        const issue = String(ingest.last_error || '').trim();
        appendOperatorRow(
          panel,
          `ARGUS ingest: ${ingestState}`,
          issue || `Latency ${Math.round(Number(ingest.latency_ms || 0))} ms`,
          issue || ingestState === 'error' ? 'warning' : 'ready',
        );
        const machines = Array.isArray(fleet.machines) ? fleet.machines : [];
        machines.forEach((machine) => {
          const state = String(machine.state || 'unknown');
          appendOperatorRow(panel, `${machine.label || machine.id}: ${state}`, String(machine.detail || machine.worker_state || ''), state === 'error' || state === 'offline' ? 'warning' : 'ready');
        });
        return;
      }
    } catch (error) {
      if (current()) operatorMessage(panel, `Unable to load this local status: ${String(error && error.message || 'unknown error')}`, 'warning');
    }
  }

  function ensureTravelMapDialog() {
    // Persistent category rail + docked open panel in unused landing space.
    // Never shrinks conversation viewport; never displaces brand header/composer.
    let dlg = document.getElementById('biggyTravelMapDialog');
    if (dlg) {
      mountTravelRailInWorkspace(dlg);
      return dlg;
    }
    const mainChat = document.getElementById('mainChat');
    if (!mainChat) return null;
    const legacy = document.getElementById('biggyTravelCenterPanelSlot');
    if (legacy && legacy.parentNode) legacy.parentNode.removeChild(legacy);

    dlg = el('aside', 'biggy-travel-dock is-collapsed');
    dlg.id = 'biggyTravelMapDialog';
    dlg.setAttribute('data-testid', 'biggy-travel-map');
    dlg.setAttribute('data-layout-slot', 'docked_landing_panel');
    dlg.setAttribute('data-displaces-conversation', 'false');
    dlg.setAttribute('aria-label', 'Travel category rail');
    dlg.setAttribute('data-open-panel-scale', 'workspace');
    dlg.style.setProperty('--biggy-travel-dock-width', 'min(30vw, 560px)');
    // Rail stays visible; panel opens on category select / travel content.
    dlg.hidden = false;
    const railBtns = TRAVEL_CATEGORIES.map((label) => {
      const key = railCategoryKey(label);
      return (
        `<button type="button" class="biggy-category-rail-btn" data-category="${key}"` +
        ` id="biggyCatRail-${key}" title="${label}" aria-pressed="false">${label}</button>`
      );
    }).join('');
    dlg.innerHTML =
      `<nav class="biggy-category-rail" id="biggyCategoryRail" aria-label="Travel categories">${railBtns}</nav>` +
      `<div class="biggy-travel-panel" id="biggyTravelPanel">` +
      `<div class="biggy-travel-dock-resize" id="biggyTravelDockResize" title="Resize" aria-hidden="true"></div>` +
      `<div class="biggy-travel-map-chrome">` +
      `<button type="button" id="biggyTravelDockCollapse" class="biggy-travel-dock-collapse" title="Collapse panel" aria-expanded="false">⟩</button>` +
      `<div class="biggy-travel-map-title" id="biggyTravelPanelTitle">Travel</div>` +
      `<button type="button" id="biggyPlannerOpenWorkspace" class="biggy-planner-open-workspace" hidden ` +
      `data-testid="biggy-planner-open-workspace" aria-expanded="false" aria-controls="biggyPlannerWorkspace" ` +
      `title="Open Biggy Workspace (PLATO)">Open Workspace</button>` +
      `<button type="button" id="biggyPlannerOpenWhiteboard" class="biggy-planner-open-workspace" hidden ` +
      `data-testid="biggy-planner-open-whiteboard" aria-expanded="false" aria-controls="biggyPlannerWorkspace" ` +
      `title="Open default Whimsical Whiteboard">Whiteboard</button>` +
      `<div class="biggy-travel-map-meta" id="biggyTravelMapMeta"></div>` +
      `<button type="button" id="biggyTravelMapClose" class="biggy-travel-map-close" title="Close panel">×</button>` +
      `</div>` +
      `<div class="biggy-travel-dock-body" id="biggyTravelDockBody">` +
      `<div class="biggy-travel-map-stage" id="biggyTravelMapStage">` +
      `<div id="biggyTravelMapCanvas" class="biggy-travel-map-canvas" role="img" aria-label="Route map"></div>` +
      `<div class="biggy-travel-map-zoom" id="biggyTravelMapZoom" hidden>` +
      `<button type="button" id="biggyTravelMapZoomIn" class="biggy-travel-map-zoom-btn" data-testid="biggy-map-zoom-in" title="Zoom in" aria-label="Zoom in">+</button>` +
      `<button type="button" id="biggyTravelMapZoomOut" class="biggy-travel-map-zoom-btn" data-testid="biggy-map-zoom-out" title="Zoom out" aria-label="Zoom out">−</button>` +
      `</div>` +
      `</div>` +
      `<div class="biggy-travel-map-actions" id="biggyTravelMapActions"></div>` +
      `<div class="biggy-travel-lodging" id="biggyTravelLodging" hidden>` +
      `<div class="biggy-travel-lodging-title" id="biggyTravelRecTitle">Options</div>` +
      `<div class="biggy-travel-lodging-cards" id="biggyTravelLodgingCards"></div>` +
      `<div class="biggy-travel-lodging-note" id="biggyTravelLodgingNote"></div>` +
      `</div>` +
      `<div class="biggy-travel-map-note" id="biggyTravelMapNote"></div>` +
      `<section class="biggy-weather-state" id="biggyWeatherState" hidden>` +
      `<form class="biggy-weather-zip-form" id="biggyWeatherZipForm">` +
      `<label for="biggyWeatherZip">Weather ZIP</label>` +
      `<input id="biggyWeatherZip" name="zip" inputmode="numeric" autocomplete="postal-code" maxlength="5" pattern="[0-9]{5}" value="${savedWeatherZip()}" aria-label="Weather ZIP code">` +
      `<button type="submit">Load forecast</button>` +
      `<div class="biggy-weather-radar-row">` +
      `<button type="button" class="biggy-weather-radar-link" id="biggyWeatherNowcoastBtn" data-testid="biggy-weather-nowcoast-primary" title="Open NOAA NowCast in ARGUS">NowCast</button>` +
      `<button type="button" class="biggy-weather-radar-link" id="biggyWeatherMyradarBtn" data-testid="biggy-weather-myradar" title="Open MyRadar Gulf map in ARGUS">Open MyRadar</button>` +
      `</div>` +
      `</form>` +
      `<div class="biggy-weather-current" id="biggyWeatherCurrent"></div>` +
      `<div class="biggy-weather-forecast" id="biggyWeatherForecast"></div>` +
      `<section class="biggy-gulf-radar" id="biggyGulfRadarPanel" hidden>` +
      `<div class="biggy-gulf-radar-title">Gulf regional radar · NOAA WMS</div>` +
      `<div class="biggy-gulf-radar-meta" id="biggyGulfRadarMeta"></div>` +
      `<img class="biggy-gulf-radar-image" id="biggyGulfRadarImage" alt="Gulf regional base reflectivity radar" decoding="async">` +
      `<div class="biggy-gulf-radar-links" id="biggyGulfRadarLinks"></div>` +
      `<div class="biggy-gulf-radar-status" id="biggyGulfRadarStatus"></div>` +
      `</section>` +
      `<div class="biggy-weather-status" id="biggyWeatherStatus">Forecast has not been loaded yet.</div>` +
      `</section>` +
      `<section class="biggy-galaxy-filter-state" id="biggyGalaxyFilterState" hidden>` +
      `<div class="biggy-galaxy-filter-status" id="biggyGalaxyFilterStatus">Full galaxy · centered on BIGGY PROMPT</div>` +
      `<div class="biggy-galaxy-filter-tree" id="biggyGalaxyFilterTree" role="tree" aria-label="RAG directory tree"></div>` +
      `</section>` +
      `<div class="biggy-operator-state" id="biggyOperatorState" hidden>` +
      `<div class="biggy-operator-panel" data-biggy-operator-panel="planner" hidden></div>` +
      `<div class="biggy-operator-panel" data-biggy-operator-panel="phone" hidden></div>` +
      `<div class="biggy-operator-panel" data-biggy-operator-panel="calendar" hidden></div>` +
      `<div class="biggy-operator-panel" data-biggy-operator-panel="mail" hidden></div>` +
      `<div class="biggy-operator-panel" data-biggy-operator-panel="tasks" hidden></div>` +
      `<div class="biggy-operator-panel" data-biggy-operator-panel="notes" hidden></div>` +
      `<div class="biggy-operator-panel" data-biggy-operator-panel="alerts" hidden></div>` +
      `</div>` +
      `<div class="biggy-travel-empty-cat" id="biggyTravelEmptyCat" hidden>No options loaded for this category yet.</div>` +
      `</div>` +
      `</div>`;
    mainChat.appendChild(dlg);
    mountTravelRailInWorkspace(dlg);

    const setCollapsed = (collapsed) => {
      if (collapsed) delete dlg.__biggyFilterOwner;
      if (collapsed && dlg.getAttribute('data-active-category') === 'notes') dlg.__biggyNotesEpoch = (dlg.__biggyNotesEpoch || 0) + 1;
      dlg.classList.toggle('is-collapsed', !!collapsed);
      if (collapsed) clearCalendarConflictHighlight(dlg);
      const collapseBtn = dlg.querySelector('#biggyTravelDockCollapse');
      if (collapseBtn) collapseBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      if (!collapsed) {
        // Any card opened from the PA categories presents its navigation rail
        // as part of the same action, so the remaining cards are immediately
        // available without a second PA-button click.
        closeBiggyToolsSurfaces();
        void closeBiggyHermesPanelSurfaces();
        setBiggyPaRailOpen(true);
        try { if (mapInstance) mapInstance.resize(); } catch (_) {}
        scheduleTravelMapCameraFit('open');
      }
    };
    dlg.__biggySetCollapsed = setCollapsed;
    const categoryButtons = () => {
      const rail = document.getElementById('biggyCategoryRail');
      return rail ? rail.querySelectorAll('.biggy-category-rail-btn[data-category]') : [];
    };

    const setActiveCategory = (category, { open = true } = {}) => {
      documentPresentationSurfaceSerial++;
      const key = mapRecCategoryToRail(category);
      if (key !== 'filter') delete dlg.__biggyFilterOwner;
      if (open && ['travel', 'lodging', 'meals', 'entertainment', 'fuel', 'weather'].includes(key)) {
        setArgusRagPanelVisible(false, null, true);
      }
      // Each Calendar card open resets overlays to every listed calendar enabled.
      if (key === 'calendar') resetCalendarOverlayDefaults(dlg);
      dlg.setAttribute('data-active-category', key);
      categoryButtons().forEach((btn) => {
        const on = btn.getAttribute('data-category') === key;
        btn.classList.toggle('is-active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      const titleEl = dlg.querySelector('#biggyTravelPanelTitle');
      if (titleEl) {
        titleEl.textContent = TRAVEL_CATEGORIES.find((x) => railCategoryKey(x) === key) || 'Travel';
      }
      const openWorkspaceBtn = dlg.querySelector('#biggyPlannerOpenWorkspace');
      if (openWorkspaceBtn) {
        const showOpenWorkspace = key === 'planner';
        openWorkspaceBtn.hidden = !showOpenWorkspace;
        if (!showOpenWorkspace) openWorkspaceBtn.setAttribute('aria-expanded', 'false');
      }
      const whiteboardBtn = dlg.querySelector('#biggyPlannerOpenWhiteboard');
      if (whiteboardBtn) {
        whiteboardBtn.hidden = key !== 'planner';
        if (key !== 'planner') whiteboardBtn.setAttribute('aria-expanded', 'false');
      }
      const mapCanvas = dlg.querySelector('#biggyTravelMapCanvas');
      const mapStage = dlg.querySelector('#biggyTravelMapStage');
      const mapActions = dlg.querySelector('#biggyTravelMapActions');
      const mapNote = dlg.querySelector('#biggyTravelMapNote');
      const lodging = dlg.querySelector('#biggyTravelLodging');
      const operatorState = dlg.querySelector('#biggyOperatorState');
      const weatherState = dlg.querySelector('#biggyWeatherState');
      const filterState = dlg.querySelector('#biggyGalaxyFilterState');
      const empty = dlg.querySelector('#biggyTravelEmptyCat');
      const showTravel = key === 'travel';
      const showWeather = key === 'weather';
      const showFilter = key === 'filter';
      const showOperator = ['phone', 'planner', 'calendar', 'mail', 'tasks', 'notes', 'alerts'].includes(key);
      const recommendationKey = lodging
        ? mapRecCategoryToRail(lodging.getAttribute('data-rec-category') || '')
        : '';
      const showRecommendation = !!(
        lodging && !showTravel && !showWeather && !showFilter && key === recommendationKey &&
        lodging.getAttribute('data-has-cards') === '1'
      );
      if (mapCanvas) mapCanvas.hidden = !showTravel;
      if (mapStage) mapStage.hidden = !showTravel;
      if (mapActions) mapActions.hidden = !showTravel;
      applyTravelMapZoomControls({ travelCategoryVisible: showTravel });
      if (mapNote) mapNote.hidden = !showTravel;
      if (weatherState) weatherState.hidden = !showWeather;
      if (filterState) filterState.hidden = !showFilter;
      if (lodging) {
        lodging.hidden = !showRecommendation;
      }
      if (operatorState) {
        operatorState.hidden = !showOperator;
        operatorState.querySelectorAll('[data-biggy-operator-panel]').forEach((panel) => {
          panel.hidden = panel.getAttribute('data-biggy-operator-panel') !== key;
        });
      }
      if (empty) {
        empty.hidden = showTravel || showWeather || showFilter || showRecommendation || showOperator;
      }
      if (open) {
        dlg.hidden = false;
        setCollapsed(false);
        scheduleBiggySharedCenterline();
      }
    };
    dlg.__biggySetActiveCategory = setActiveCategory;

    categoryButtons().forEach((btn) => {
      btn.addEventListener('click', (ev) => {
        ev.preventDefault();
        const key = btn.getAttribute('data-category') || 'travel';
        const previousKey = dlg.getAttribute('data-active-category') || '';
        if (previousKey === 'calendar' && key !== 'calendar') clearCalendarConflictHighlight(dlg);
        if (!dlg.classList.contains('is-collapsed') && dlg.getAttribute('data-active-category') === key) {
          setCollapsed(true);
          return;
        }
        const cachedRecommendation = recommendationModelsByCategory[key];
        if (cachedRecommendation && key !== 'travel' && key !== 'weather' && key !== 'filter') {
          renderRecommendationViewModel(cachedRecommendation);
          return;
        }
        setActiveCategory(key, { open: true });
        if (key === 'filter') refreshGalaxyFilterPanel(dlg);
        if (key === 'weather') refreshWeatherPanel(dlg, savedWeatherZip());
        if (['phone', 'planner', 'calendar', 'mail', 'tasks', 'notes', 'alerts'].includes(key)) refreshOperatorPanel(dlg, key);
      });
    });

    const weatherForm = dlg.querySelector('#biggyWeatherZipForm');
    if (weatherForm) {
      weatherForm.addEventListener('submit', (ev) => {
        ev.preventDefault();
        const input = weatherForm.querySelector('#biggyWeatherZip');
        const zipCode = input && String(input.value || '').trim();
        if (!/^\d{5}$/.test(zipCode)) {
          renderWeatherPanel(dlg, { ok: false, zip: zipCode || BIGGY_DEFAULT_WEATHER_ZIP, error: 'Enter a five-digit ZIP code.' });
          return;
        }
        refreshWeatherPanel(dlg, zipCode);
      });
      wireNowcoastWeatherButton(dlg, null);
      wireMyradarWeatherButton(dlg);
    }

    const closeBtn = dlg.querySelector('#biggyTravelMapClose');
    if (closeBtn) {
      closeBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        setCollapsed(true);
      });
    }
    const openWorkspaceBtn = dlg.querySelector('#biggyPlannerOpenWorkspace');
    if (openWorkspaceBtn && openWorkspaceBtn.dataset.bound !== '1') {
      openWorkspaceBtn.dataset.bound = '1';
      installBiggyPlannerWorkspaceLifecycle();
      openWorkspaceBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        openBiggyPlannerWorkspace();
      });
    }
    const whiteboardBtn = dlg.querySelector('#biggyPlannerOpenWhiteboard');
    if (whiteboardBtn && whiteboardBtn.dataset.bound !== '1') {
      whiteboardBtn.dataset.bound = '1';
      installBiggyPlannerWorkspaceLifecycle();
      whiteboardBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        openBiggyVisualWhiteboard();
      });
    }
    const collapseBtn = dlg.querySelector('#biggyTravelDockCollapse');
    if (collapseBtn) {
      collapseBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        setCollapsed(true);
      });
    }
    const handle = dlg.querySelector('#biggyTravelDockResize');
    if (handle) {
      let dragging = false;
      let startX = 0;
      let startW = 0;
      handle.addEventListener('pointerdown', (ev) => {
        if (dlg.classList.contains('is-collapsed')) return;
        dragging = true;
        startX = ev.clientX;
        const panel = dlg.querySelector('#biggyTravelPanel');
        startW = panel ? panel.getBoundingClientRect().width : 720;
        handle.setPointerCapture(ev.pointerId);
        ev.preventDefault();
      });
      handle.addEventListener('pointermove', (ev) => {
        if (!dragging) return;
        const dx = startX - ev.clientX;
        const next = Math.max(480, Math.min(860, startW + dx));
        dlg.style.setProperty('--biggy-travel-dock-width', next + 'px');
        try { if (mapInstance) mapInstance.resize(); } catch (_) {}
        scheduleTravelMapCameraFit('resize');
      });
      handle.addEventListener('pointerup', () => { dragging = false; });
      handle.addEventListener('pointercancel', () => { dragging = false; });
    }
    const zoomOutBtn = dlg.querySelector('#biggyTravelMapZoomOut');
    if (zoomOutBtn && zoomOutBtn.dataset.bound !== '1') {
      zoomOutBtn.dataset.bound = '1';
      zoomOutBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        nudgeTravelMapZoom(-1);
      });
    }
    const zoomInBtn = dlg.querySelector('#biggyTravelMapZoomIn');
    if (zoomInBtn && zoomInBtn.dataset.bound !== '1') {
      zoomInBtn.dataset.bound = '1';
      zoomInBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        nudgeTravelMapZoom(1);
      });
    }
    if (!window.__biggyMapCameraResizeBound) {
      window.__biggyMapCameraResizeBound = true;
      window.addEventListener('resize', () => scheduleTravelMapCameraFit('resize'));
    }
    setActiveCategory('travel', { open: false });
    return dlg;
  }

  // Categories are Biggy-level navigation.  Keep this rail exposed as the top
  // layer of the collapsed right sidebar, mirroring Hermes's left navigation;
  // category content itself continues to open only on demand.
  function mountTravelRailInWorkspace(dlg) {
    const rail = dlg && dlg.querySelector('#biggyCategoryRail');
    const mainChat = document.getElementById('mainChat');
    if (!rail || !mainChat) return;
    if (rail.parentElement !== mainChat) mainChat.appendChild(rail);
    const filter = rail.querySelector('[data-category="filter"]');
    if (filter) filter.hidden = true;
  }

  function hideTravelMap() {
    const dlg = document.getElementById('biggyTravelMapDialog');
    if (dlg) {
      // Keep persistent rail; only collapse the open panel.
      if (typeof dlg.__biggySetCollapsed === 'function') dlg.__biggySetCollapsed(true);
      else dlg.classList.add('is-collapsed');
    }
    releaseTravelMap();
  }

  // Incremented whenever a non-travel result takes visual ownership.  Mapbox
  // initialization is asynchronous; without this generation check an older
  // travel request can finish later and reopen its panel over a RAG result.
  let travelVisualEpoch = 0;
  let dismissedTravelCorrelation = '';
  let travelHydrationKey = '';

  function travelHydrationIdentity(sessionId, correlation, message) {
    return JSON.stringify([sessionId, correlation,
      message.map_view_model, message.recommendation_view_model,
      message.trip_plan_view_model, message.lodging_view_model,
      message.visual_action_view_model, message.weather_briefing,
      message.radar_view_model, message.calendar_evidence]);
  }

  function invalidateTravelVisuals({ preserveFilter = false } = {}) {
    travelVisualEpoch += 1;
    travelHydrationKey = '';
    lastMapModelKey = '';
    lastMapViewModel = null;
    lastAttemptedViewportKey = '';
    pendingMapCameraViewport = '';
    pendingMapViewModel = null;
    mapZoomStep = 0;
    mapZoomRouteKey = '';
    if (!preserveFilter) hideTravelMap();
    const dlg = document.getElementById('biggyTravelMapDialog');
    if (dlg) {
      const meta = dlg.querySelector('#biggyTravelMapMeta');
      const canvas = dlg.querySelector('#biggyTravelMapCanvas');
      const actions = dlg.querySelector('#biggyTravelMapActions');
      const note = dlg.querySelector('#biggyTravelMapNote');
      const cards = dlg.querySelector('#biggyTravelLodgingCards');
      const recNote = dlg.querySelector('#biggyTravelLodgingNote');
      const recSection = dlg.querySelector('#biggyTravelLodging, #biggyTravelRecommendations');
      if (meta) meta.textContent = '';
      if (canvas) canvas.replaceChildren();
      if (actions) {
        actions.replaceChildren();
        actions.removeAttribute('data-action-category');
      }
      if (note) note.textContent = '';
      if (cards) cards.replaceChildren();
      if (recNote) recNote.textContent = '';
      if (recSection) {
        recSection.hidden = true;
        recSection.removeAttribute('data-has-cards');
        recSection.removeAttribute('data-rec-category');
      }
      dlg.classList.remove('has-lodging');
      dlg.removeAttribute('data-rec-category');
    }
    Object.keys(recommendationModelsByCategory).forEach((key) => {
      delete recommendationModelsByCategory[key];
    });
    return travelVisualEpoch;
  }

  function modelKey(mvm) {
    try {
      const o = mvm && mvm.origin;
      const d = mvm && mvm.destination;
      return [o && o.lat, o && o.lon, d && d.lat, d && d.lon, mvm && mvm.route && (mvm.route.distance_mi != null ? mvm.route.distance_mi : mvm.route.distance_km)].join('|');
    } catch (_) {
      return String(Date.now());
    }
  }

  async function fetchMapboxToken() {
    const resp = await fetch(MAP_CONFIG_URL, { credentials: 'same-origin' });
    if (!resp.ok) return { available: false, reason: 'HTTP_' + resp.status };
    const cfg = await resp.json();
    return cfg && typeof cfg === 'object' ? cfg : { available: false, reason: 'BAD_CONFIG' };
  }

  function decodePolyline(encoded, precision) {
    const factor = Math.pow(10, precision == null ? 5 : precision);
    const coordinates = [];
    let index = 0;
    let lat = 0;
    let lng = 0;
    const str = String(encoded || '');
    while (index < str.length) {
      let result = 0;
      let shift = 0;
      let byte = 0;
      do {
        byte = str.charCodeAt(index++) - 63;
        result |= (byte & 0x1f) << shift;
        shift += 5;
      } while (byte >= 0x20 && index < str.length);
      const dlat = (result & 1) ? ~(result >> 1) : (result >> 1);
      lat += dlat;
      result = 0;
      shift = 0;
      do {
        byte = str.charCodeAt(index++) - 63;
        result |= (byte & 0x1f) << shift;
        shift += 5;
      } while (byte >= 0x20 && index < str.length);
      const dlng = (result & 1) ? ~(result >> 1) : (result >> 1);
      lng += dlng;
      coordinates.push([lng / factor, lat / factor]);
    }
    return coordinates;
  }

  function decodeRouteCoordinates(geometry) {
    if (!geometry) return [];
    if (typeof geometry === 'string') return decodePolyline(geometry);
    const coords = geometry.coordinates;
    if (typeof coords === 'string') return decodePolyline(coords);
    if (geometry.type === 'LineString' && Array.isArray(coords)) {
      return coords.filter((point) => Array.isArray(point) && point.length >= 2 &&
        Number.isFinite(Number(point[0])) && Number.isFinite(Number(point[1])));
    }
    return [];
  }

  function routeCameraBounds(coordinates) {
    let west = Infinity;
    let south = Infinity;
    let east = -Infinity;
    let north = -Infinity;
    (coordinates || []).forEach((point) => {
      const lon = Number(point && point[0]);
      const lat = Number(point && point[1]);
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) return;
      if (lon < west) west = lon;
      if (lon > east) east = lon;
      if (lat < south) south = lat;
      if (lat > north) north = lat;
    });
    if (!Number.isFinite(west) || !Number.isFinite(south) || !Number.isFinite(east) || !Number.isFinite(north)) {
      return null;
    }
    return { west, south, east, north };
  }

  function routeCameraPadding(width, height) {
    const minSide = Math.max(1, Math.min(Number(width) || 0, Number(height) || 0));
    return Math.round(Math.max(24, Math.min(72, minSide * 0.08)));
  }

  function shouldApplyRouteCameraFit(state) {
    const width = Number(state && state.containerWidth);
    const height = Number(state && state.containerHeight);
    return width >= MAP_CAMERA_MIN_WIDTH && height >= MAP_CAMERA_MIN_HEIGHT;
  }

  function clampTravelMapZoomStep(step) {
    const value = Math.round(Number(step) || 0);
    return Math.max(MAP_ZOOM_STEP_MIN, Math.min(MAP_ZOOM_STEP_MAX, value));
  }

  function nextTravelMapZoomState(state) {
    const routeKey = String((state && state.routeKey) || '');
    const previousRouteKey = String((state && state.previousRouteKey) || '');
    const delta = Number(state && state.delta);
    if (routeKey && previousRouteKey && routeKey !== previousRouteKey) {
      return { step: 0, reset: true };
    }
    const current = clampTravelMapZoomStep(state && state.step);
    if (!Number.isFinite(delta) || delta === 0) return { step: current, reset: false };
    return { step: clampTravelMapZoomStep(current + delta), reset: false };
  }

  function travelMapZoomAvailability(state) {
    const travelCategoryVisible = !!(state && state.travelCategoryVisible);
    const hasImage = !!(state && state.hasImage);
    const loading = !!(state && state.loading);
    const failed = !!(state && state.failed);
    if (!travelCategoryVisible || loading || failed || !hasImage) {
      return { visible: false, inEnabled: false, outEnabled: false };
    }
    const step = clampTravelMapZoomStep(state && state.zoomStep);
    return {
      visible: true,
      inEnabled: step < MAP_ZOOM_STEP_MAX,
      outEnabled: step > MAP_ZOOM_STEP_MIN,
    };
  }

  function applyTravelMapZoomControls(state) {
    const canvas = document.getElementById('biggyTravelMapCanvas');
    const travelCategoryVisible = state && Object.prototype.hasOwnProperty.call(state, 'travelCategoryVisible')
      ? !!(state.travelCategoryVisible)
      : !!(canvas && !canvas.hidden);
    const plan = travelMapZoomAvailability({
      travelCategoryVisible,
      hasImage: !!(state && Object.prototype.hasOwnProperty.call(state, 'hasImage') ? state.hasImage : staticMapImage),
      loading: !!(state && state.loading),
      failed: !!(state && state.failed),
      zoomStep: mapZoomStep,
    });
    const zoom = document.getElementById('biggyTravelMapZoom');
    const inn = document.getElementById('biggyTravelMapZoomIn');
    const out = document.getElementById('biggyTravelMapZoomOut');
    if (zoom) zoom.hidden = !plan.visible;
    if (inn) inn.disabled = !plan.inEnabled;
    if (out) out.disabled = !plan.outEnabled;
    return plan;
  }

  function updateTravelMapZoomControls() {
    return applyTravelMapZoomControls();
  }

  function nudgeTravelMapZoom(delta) {
    const plan = travelMapZoomAvailability({
      travelCategoryVisible: true,
      hasImage: !!staticMapImage,
      zoomStep: mapZoomStep,
    });
    if (!plan.visible) return;
    const next = nextTravelMapZoomState({
      step: mapZoomStep,
      delta,
      routeKey: mapZoomRouteKey,
      previousRouteKey: mapZoomRouteKey,
    });
    if (next.step === mapZoomStep) {
      updateTravelMapZoomControls();
      return;
    }
    mapZoomStep = next.step;
    updateTravelMapZoomControls();
    if (lastMapViewModel) renderMapViewModel(lastMapViewModel);
  }

  function routeCameraLngLatToWorld(lon, lat) {
    const x = (Number(lon) + 180) / 360;
    const sin = Math.sin((Number(lat) * Math.PI) / 180);
    const y = 0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI);
    return { x, y };
  }

  function routeCameraCenterZoom(bounds, width, height, padding) {
    if (!bounds) return null;
    const lon = (Number(bounds.west) + Number(bounds.east)) / 2;
    const lat = (Number(bounds.south) + Number(bounds.north)) / 2;
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
    const usableW = Math.max(1, Number(width) - 2 * Number(padding || 0));
    const usableH = Math.max(1, Number(height) - 2 * Number(padding || 0));
    const nw = routeCameraLngLatToWorld(bounds.west, bounds.north);
    const se = routeCameraLngLatToWorld(bounds.east, bounds.south);
    const dx = Math.max(1e-12, Math.abs(se.x - nw.x));
    const dy = Math.max(1e-12, Math.abs(se.y - nw.y));
    const zoomX = Math.log2(usableW / (dx * 512));
    const zoomY = Math.log2(usableH / (dy * 512));
    const zoom = Math.max(0, Math.min(20, Math.min(zoomX, zoomY)));
    return { lon, lat, zoom };
  }

  function travelMapFitBounds(mvm) {
    const routeCoordinates = decodeRouteCoordinates(mvm && mvm.route && mvm.route.geometry);
    const points = simplifyRouteCoordinates(routeCoordinates).slice();
    const origin = (mvm && mvm.origin) || {};
    const destination = (mvm && mvm.destination) || {};
    if (Number.isFinite(Number(origin.lon)) && Number.isFinite(Number(origin.lat))) {
      points.push([Number(origin.lon), Number(origin.lat)]);
    }
    if (Number.isFinite(Number(destination.lon)) && Number.isFinite(Number(destination.lat))) {
      points.push([Number(destination.lon), Number(destination.lat)]);
    }
    return routeCameraBounds(points);
  }

  function simplifyRouteCoordinates(coordinates) {
    const valid = (coordinates || []).filter((point) => Array.isArray(point) && point.length >= 2 &&
      Number.isFinite(Number(point[0])) && Number.isFinite(Number(point[1])));
    if (valid.length <= 80) return valid.slice();
    const stride = Math.max(1, Math.ceil(valid.length / 80));
    const seen = Object.create(null);
    const indexes = [];
    const addIndex = (index) => {
      if (index < 0 || index >= valid.length || seen[index]) return;
      seen[index] = true;
      indexes.push(index);
    };
    for (let index = 0; index < valid.length; index += stride) addIndex(index);
    addIndex(0);
    addIndex(valid.length - 1);
    const bounds = routeCameraBounds(valid);
    if (bounds) {
      valid.forEach((point, index) => {
        const lon = Number(point[0]);
        const lat = Number(point[1]);
        if (lon === bounds.west || lon === bounds.east || lat === bounds.south || lat === bounds.north) {
          addIndex(index);
        }
      });
    }
    indexes.sort((left, right) => left - right);
    return indexes.map((index) => valid[index]);
  }

  function mapViewportKey(width, height, padding, zoomStep) {
    return [
      Math.round(width),
      Math.round(height),
      Math.round(padding),
      clampTravelMapZoomStep(zoomStep),
    ].join('x');
  }

  async function waitForVisibleMapCanvas(canvas) {
    if (!canvas) return { width: 900, height: 500, ready: false };
    const timeoutMs = 2500;
    const started = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
    const now = () => ((typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now());
    let lastW = 0;
    let lastH = 0;
    let stableFrames = 0;
    return await new Promise((resolve) => {
      const tick = () => {
        const dlg = canvas.closest ? canvas.closest('#biggyTravelMapDialog') : null;
        const collapsed = !!(dlg && dlg.classList && dlg.classList.contains('is-collapsed'));
        const width = Number(canvas.clientWidth || 0);
        const height = Number(canvas.clientHeight || 0);
        if (!collapsed && !canvas.hidden && width >= MAP_CAMERA_MIN_WIDTH && height >= MAP_CAMERA_MIN_HEIGHT) {
          if (width === lastW && height === lastH) stableFrames += 1;
          else {
            lastW = width;
            lastH = height;
            stableFrames = 0;
          }
          if (stableFrames >= 2) {
            resolve({ width, height, ready: true });
            return;
          }
        } else {
          lastW = 0;
          lastH = 0;
          stableFrames = 0;
        }
        if (now() - started >= timeoutMs) {
          resolve({
            width: Math.max(width, 900),
            height: Math.max(height, 500),
            ready: false,
          });
          return;
        }
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(tick);
        else setTimeout(tick, 16);
      };
      tick();
    });
  }

  function travelMapCameraFitPlan(state) {
    const width = Number(state && state.containerWidth);
    const height = Number(state && state.containerHeight);
    const zoomStep = clampTravelMapZoomStep(state && state.zoomStep);
    const desired = shouldApplyRouteCameraFit({ containerWidth: width, containerHeight: height })
      ? mapViewportKey(width, height, routeCameraPadding(width, height), zoomStep)
      : '';
    const last = String((state && state.lastViewportKey) || '');
    const pendingIn = String((state && state.pendingViewport) || '');
    const hasImage = !!(state && state.hasImage);
    if (state && state.inFlight) {
      const nextPending = desired && desired !== last ? desired : pendingIn;
      if (nextPending && nextPending !== last) {
        return { action: 'pend', pendingViewport: nextPending };
      }
      return { action: 'skip', pendingViewport: pendingIn };
    }
    const target = desired || pendingIn;
    if (!target) return { action: 'skip', pendingViewport: '' };
    if (hasImage && target === last) return { action: 'skip', pendingViewport: '' };
    return { action: 'render', pendingViewport: '' };
  }

  function readTravelMapCanvasViewport() {
    const canvas = document.getElementById('biggyTravelMapCanvas');
    if (!canvas || canvas.hidden) return { width: 0, height: 0 };
    return { width: Number(canvas.clientWidth || 0), height: Number(canvas.clientHeight || 0) };
  }

  function applyTravelMapCameraFit() {
    if (!lastMapViewModel) return;
    const size = readTravelMapCanvasViewport();
    const plan = travelMapCameraFitPlan({
      containerWidth: size.width,
      containerHeight: size.height,
      lastViewportKey: lastMapViewportKey,
      pendingViewport: pendingMapCameraViewport,
      hasImage: !!staticMapImage,
      inFlight: !!mapRenderPromise,
      zoomStep: mapZoomStep,
    });
    pendingMapCameraViewport = plan.pendingViewport || '';
    if (plan.action === 'render') return renderMapViewModel(lastMapViewModel);
  }

  function scheduleTravelMapCameraFit(reason) {
    window.clearTimeout(mapCameraFitTimer);
    mapCameraFitTimer = window.setTimeout(applyTravelMapCameraFit, reason === 'resize' ? 120 : 0);
  }

  function staticMapUrl(mvm, token, viewport) {
    const routeCoordinates = decodeRouteCoordinates(mvm && mvm.route && mvm.route.geometry);
    const simplified = simplifyRouteCoordinates(routeCoordinates);
    const origin = (mvm && mvm.origin) || {};
    const destination = (mvm && mvm.destination) || {};
    const features = [];
    if (simplified.length >= 2) {
      features.push({
        type: 'Feature',
        properties: { stroke: '#2f6fed', 'stroke-width': 5, 'stroke-opacity': 0.92 },
        geometry: { type: 'LineString', coordinates: simplified },
      });
    }
    [
      [origin, '#1a7f37', 'a'],
      [destination, '#cf222e', 'b'],
    ].forEach(([point, color, symbol]) => {
      if (Number.isFinite(Number(point.lon)) && Number.isFinite(Number(point.lat))) {
        features.push({
          type: 'Feature',
          properties: { 'marker-color': color, 'marker-size': 'small', 'marker-symbol': symbol },
          geometry: { type: 'Point', coordinates: [Number(point.lon), Number(point.lat)] },
        });
      }
    });
    if (!features.length) return '';
    const width = Math.max(1, Math.min(1280, Math.round(Number(viewport && viewport.width) || 900)));
    const height = Math.max(1, Math.min(1280, Math.round(Number(viewport && viewport.height) || 500)));
    const padding = Number.isFinite(Number(viewport && viewport.padding))
      ? Math.round(Number(viewport.padding))
      : routeCameraPadding(width, height);
    const zoomStep = clampTravelMapZoomStep(viewport && viewport.zoomStep);
    const overlay = encodeURIComponent(JSON.stringify({ type: 'FeatureCollection', features }));
    const bounds = travelMapFitBounds(mvm);
    const camera = routeCameraCenterZoom(bounds, width, height, padding);
    if (zoomStep !== 0 && camera) {
      const zoom = Math.max(0, Math.min(20, camera.zoom + zoomStep));
      return `https://api.mapbox.com/styles/v1/mapbox/streets-v12/static/geojson(${overlay})/`
        + `${Number(camera.lon).toFixed(5)},${Number(camera.lat).toFixed(5)},${zoom.toFixed(2)}/${width}x${height}@2x`
        + `?access_token=${encodeURIComponent(String(token || ''))}`;
    }
    return `https://api.mapbox.com/styles/v1/mapbox/streets-v12/static/geojson(${overlay})/auto/${width}x${height}@2x`
      + `?padding=${padding}&access_token=${encodeURIComponent(String(token || ''))}`;
  }

  async function renderMapViewModelOnce(mvm) {
    if (!mvm || typeof mvm !== 'object') return false;
    const renderEpoch = travelVisualEpoch;
    if (mvm.available === false) {
      const dlg = ensureTravelMapDialog();
      if (!dlg) return;
      dlg.hidden = false;
      if (typeof dlg.__biggySetActiveCategory === 'function') {
        dlg.__biggySetActiveCategory('travel', { open: true });
      }
      const note = dlg.querySelector('#biggyTravelMapNote');
      if (note) note.textContent = 'Map unavailable: ' + String(mvm.reason || 'no route model');
      applyTravelMapZoomControls({ failed: true, hasImage: false });
      finishOwnedSurface(captureRoundTripOwner(mvm.correlation_id), 'map', {outcome: 'unavailable', map: 'unavailable'});
      return false;
    }
    const mapSchema = String(mvm.schema || '');
    const mapEmitter = String(mvm.emitted_by || '');
    if (!['argus.map_view_model.v1', 'jarvis.map_view_model.v1'].includes(mapSchema) ||
        !['A.R.G.U.S. PA Tool', '3 AI Agent', 'Jarvis II PA Tool', 'VoiceModule'].includes(mapEmitter)) {
      finishOwnedSurface(captureRoundTripOwner(mvm.correlation_id), 'map', {outcome: 'unavailable', map: 'unavailable'});
      return false; // refuse untrusted map models
    }
    const dlg = ensureTravelMapDialog();
    if (!dlg) {
      finishOwnedSurface(captureRoundTripOwner(mvm.correlation_id), 'map', {outcome: 'unavailable', map: 'unavailable'});
      return false;
    }
    dlg.hidden = false;
    if (typeof dlg.__biggySetActiveCategory === 'function') {
      dlg.__biggySetActiveCategory('travel', { open: true });
    } else if (typeof dlg.__biggySetCollapsed === 'function') {
      dlg.__biggySetCollapsed(false);
    }
    const meta = dlg.querySelector('#biggyTravelMapMeta');
    const note = dlg.querySelector('#biggyTravelMapNote');
    const actions = dlg.querySelector('#biggyTravelMapActions');
    const canvas = dlg.querySelector('#biggyTravelMapCanvas');
    const o = mvm.origin || {};
    const d = mvm.destination || {};
    if (meta) {
      meta.textContent =
        String(o.label || 'Origin').slice(0, 48) +
        ' → ' +
        String(d.label || 'Destination').slice(0, 48) +
        (function () {
          const r = mvm.route || {};
          let mi = r.distance_mi;
          if (mi == null && r.distance_km != null) mi = Math.round(Number(r.distance_km) * 0.621371 * 10) / 10;
          if (mi == null && r.distance_m != null) mi = Math.round((Number(r.distance_m) / 1609.344) * 10) / 10;
          return mi != null ? ` · ${mi} mi / ${r.duration_min} min` : '';
        })();
    }
    if (actions) {
      actions.innerHTML = '';
      actions.setAttribute('data-action-category', 'travel');
      const nav = mvm.navigation || {};
      // Optional buttons from model only — public O/D params; no auto-launch.
      if (nav.waze_url) {
        const a = document.createElement('a');
        a.className = 'biggy-travel-nav-btn';
        a.href = String(nav.waze_url);
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = 'Send to Waze';
        a.setAttribute('data-testid', 'biggy-nav-waze');
        actions.appendChild(a);
      }
      if (nav.google_maps_url) {
        const a = document.createElement('a');
        a.className = 'biggy-travel-nav-btn';
        a.href = String(nav.google_maps_url);
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = 'Open in Google Maps';
        a.setAttribute('data-testid', 'biggy-nav-gmaps');
        actions.appendChild(a);
      }
    }
    lastMapViewModel = mvm;
    const key = modelKey(mvm);
    const zoomState = nextTravelMapZoomState({
      step: mapZoomStep,
      routeKey: key,
      previousRouteKey: mapZoomRouteKey,
      delta: 0,
    });
    if (zoomState.reset) mapZoomStep = 0;
    mapZoomRouteKey = key;
    const keepExisting = key === lastMapModelKey && !!staticMapImage;
    applyTravelMapZoomControls({ loading: !keepExisting, hasImage: keepExisting });
    const measured = await waitForVisibleMapCanvas(canvas);
    if (renderEpoch !== travelVisualEpoch) return false;
    if (!shouldApplyRouteCameraFit({
      containerWidth: measured.width,
      containerHeight: measured.height,
    })) {
      if (key === lastMapModelKey && staticMapImage) {
        if (note) note.textContent = 'Display only · Agent map_view_model';
        return true;
      }
    } else {
      const padding = routeCameraPadding(measured.width, measured.height);
      const viewport = mapViewportKey(measured.width, measured.height, padding, mapZoomStep);
      if (key === lastMapModelKey && staticMapImage && lastMapViewportKey === viewport) {
        if (note) note.textContent = 'Display only · Agent map_view_model';
        return true;
      }
    }

    let cfg;
    try {
      cfg = await fetchMapboxToken();
    } catch (_) {
      cfg = { available: false, reason: 'CONFIG_FETCH_FAILED' };
    }
    if (renderEpoch !== travelVisualEpoch) return false;
    if (!cfg.available || !cfg.token) {
      if (note) {
        note.textContent =
          'Mapbox unavailable (' +
          String(cfg.reason || 'token') +
          '). Config var: ' +
          String(cfg.token_env || 'BIGGY_MAPBOX_PUBLIC_TOKEN');
      }
      applyTravelMapZoomControls({ failed: true, hasImage: false });
      finishOwnedSurface(captureRoundTripOwner(mvm.correlation_id), 'map', {outcome: 'unavailable', map: 'unavailable'});
      return false;
    }
    let mapOwner = null;
    try {
      if (!canvas) {
        finishOwnedSurface(captureRoundTripOwner(mvm.correlation_id), 'map', {outcome: 'unavailable', map: 'unavailable'});
        throw new Error('map_container_missing');
      }
      const padding = routeCameraPadding(measured.width, measured.height);
      const url = staticMapUrl(mvm, cfg.token, {
        width: measured.width,
        height: measured.height,
        padding,
        zoomStep: mapZoomStep,
      });
      if (!url) {
        finishOwnedSurface(captureRoundTripOwner(mvm.correlation_id), 'map', {outcome: 'unavailable', map: 'unavailable'});
        throw new Error('route_geometry_missing');
      }
      releaseTravelMap();
      applyTravelMapZoomControls({ loading: true, hasImage: false });
      lastMapModelKey = key;
      lastMapViewportKey = mapViewportKey(measured.width, measured.height, padding, mapZoomStep);
      lastAttemptedViewportKey = lastMapViewportKey;
      canvas.innerHTML = '';
      const image = document.createElement('img');
      image.className = 'biggy-travel-static-map';
      image.alt = `Route from ${String(o.label || 'origin')} to ${String(d.label || 'destination')}`;
      image.decoding = 'async';
      image.loading = 'eager';
      canvas.appendChild(image);
      if (note) note.textContent = 'Loading verified Mapbox route…';
      mapOwner = captureRoundTripOwner(mvm.correlation_id || window.__askArgusActiveCorrelation);
      window.__biggyRoundTrip?.hold?.(mapOwner.sid, mapOwner.correlation, mapOwner.id, 'map');
      await new Promise((resolve, reject) => {
        const timeout = window.setTimeout(() => reject(new Error('mapbox_static_timeout')), 12000);
        image.addEventListener('error', () => {
          window.clearTimeout(timeout);
          reject(new Error('mapbox_static_load_error'));
        }, { once: true });
        image.addEventListener('load', () => {
          window.clearTimeout(timeout);
          resolve(true);
        }, { once: true });
        image.src = url;
      });
      if (renderEpoch !== travelVisualEpoch) {
        if (image.parentNode) image.parentNode.removeChild(image);
        releaseTravelMap();
        return false;
      }
      staticMapImage = image;
      if (renderEpoch === travelVisualEpoch) presentSurfaceWhenVisible(mapOwner, image, 'map', {useful: true, outcome: 'ready', map: 'image loaded'});
      if (note) note.textContent = 'Display only · Agent map_view_model · not a decision-maker';
      applyTravelMapZoomControls({ hasImage: true });
      return true;
    } catch (err) {
      releaseTravelMap();
      applyTravelMapZoomControls({ failed: true, hasImage: false });
      if (note) note.textContent = 'Mapbox render failed: ' + String(err && err.message || err);
      if (mapOwner && renderEpoch === travelVisualEpoch) finishOwnedSurface(mapOwner, 'map', {outcome: 'unavailable', map: 'unavailable'});
      return false;
    }
  }

  function renderMapViewModel(mvm) {
    if (mapRenderPromise) {
      // Session hydration and the completion reconciler can converge while
      // the first static image is still loading. Keep the newest route model
      // so an invalidated in-flight render cannot leave a blank Travel card.
      pendingMapViewModel = mvm;
      const size = readTravelMapCanvasViewport();
      const plan = travelMapCameraFitPlan({
        containerWidth: size.width,
        containerHeight: size.height,
        lastViewportKey: lastMapViewportKey,
        pendingViewport: pendingMapCameraViewport,
        hasImage: !!staticMapImage,
        inFlight: true,
        zoomStep: mapZoomStep,
      });
      pendingMapCameraViewport = plan.pendingViewport || '';
      return mapRenderPromise;
    }
    // A finally callback discards the retry's boolean result. Resolve with
    // the final queued render so the caller's map acknowledgment is accurate.
    mapRenderPromise = renderMapViewModelOnce(mvm).then((mapOk) => {
      mapRenderPromise = null;
      const queuedModel = pendingMapViewModel;
      pendingMapViewModel = null;
      if (queuedModel) {
        return renderMapViewModel(queuedModel);
      }
      const pending = pendingMapCameraViewport;
      if (!pending) return mapOk;
      if (pending === lastAttemptedViewportKey || pending === lastMapViewportKey) {
        pendingMapCameraViewport = '';
        return mapOk;
      }
      return applyTravelMapCameraFit() || mapOk;
    }).catch((error) => {
      mapRenderPromise = null;
      const queuedModel = pendingMapViewModel;
      pendingMapViewModel = null;
      if (queuedModel) return renderMapViewModel(queuedModel);
      throw error;
    });
    return mapRenderPromise;
  }

  window.__biggyRenderMapViewModel = renderMapViewModel;

  // The response that produced a document result owns this transition.  Apply
  // its receipt directly instead of waiting for a later session scan that can
  // race stale travel hydration or select an older assistant turn.
  window.__biggyHandleDocumentResult = function handleDocumentResult(payload, presentationOwner) {
    if (payload && payload.document_progress) { showDocumentProgress(payload); return; }
    invalidateTravelVisuals();
    clearRagTrace();
    const citation = galaxyTraceCitation(payload);
    const tracePayload = payload && (payload.retrieval_receipt || payload.active_document)
      ? payload
      : { ...(payload || {}), retrieval_receipt: citation };
    traceFromRagPayload(tracePayload);
    return autoPresentQualifiedDocument(payload,presentationOwner).catch(()=>false);
  };

  function safeLodgingHref(url) {
    const s = String(url || '').trim();
    if (!/^https:\/\//i.test(s)) return null;
    if (/^(https:\/\/)(localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|172\.(1[6-9]|2\d|3[0-1])\.|\[::1\])/i.test(s)) {
      return null;
    }
    if (/[<>"']|javascript:/i.test(s)) return null;
    return s;
  }

  function safeRecommendationHref(opt) {
    if (!opt || typeof opt !== 'object') return null;
    const address = String(opt.address || '').trim();
    if (address) {
      return 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(address);
    }
    const safe = safeLodgingHref(opt.url || opt.directions_url);
    if (!safe) return null;
    try {
      const parsed = new URL(safe);
      if (!/(^|\.)google\.[a-z.]+$/i.test(parsed.hostname)) return safe;
      const key = parsed.searchParams.has('query') ? 'query'
        : (parsed.searchParams.has('destination') ? 'destination' : '');
      if (!key) return safe;
      const raw = String(parsed.searchParams.get(key) || '').trim();
      const match = raw.match(/^(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)$/);
      if (!match) return safe;
      const first = Number(match[1]);
      const second = Number(match[2]);
      // Mapbox payloads historically emitted longitude,latitude. Only swap
      // when the first value cannot be a latitude and the second can, which
      // avoids guessing for valid latitude,longitude coordinates.
      if (Math.abs(first) > 90 && Math.abs(first) <= 180 && Math.abs(second) <= 90) {
        parsed.searchParams.set(key, `${second},${first}`);
        return parsed.toString();
      }
    } catch (_) {}
    return safe;
  }

  function ensureTravelRecommendationSection(dlg) {
    if (!dlg) return null;
    let section = dlg.querySelector('#biggyTravelLodging') || dlg.querySelector('#biggyTravelRecommendations');
    if (section) return section;
    // Migrate in place — never destroy an existing map canvas/dialog.
    section = el('div', 'biggy-travel-lodging');
    section.id = 'biggyTravelRecommendations';
    section.hidden = true;
    section.innerHTML =
      `<div class="biggy-travel-lodging-title" id="biggyTravelRecTitle">Recommendations</div>` +
      `<div class="biggy-travel-lodging-cards" id="biggyTravelLodgingCards"></div>` +
      `<div class="biggy-travel-lodging-note" id="biggyTravelLodgingNote"></div>`;
    const note = dlg.querySelector('#biggyTravelMapNote');
    if (note && note.parentNode === dlg) dlg.insertBefore(section, note);
    else dlg.appendChild(section);
    return section;
  }

  function postRenderAck(payload) {
    try {
      const corr = String((payload && payload.correlation_id) || window.__askArgusActiveCorrelation || '');
      if (!corr) return;
      const body = Object.assign({}, payload || {}, {
        schema: 'argus.render_ack.v1',
        correlation_id: corr,
        client: 'biggy_owner_webui',
      });
      window.__askArgusLastRenderAck = body;
      fetch('/api/biggy/argus-render-ack', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }).catch(function () {});
    } catch (_) {}
  }
  window.__biggyPostArgusRenderAck = postRenderAck;

  const recommendationModelsByCategory = Object.create(null);

  function renderRecommendationViewModel(rvm) {
    if (!rvm || typeof rvm !== 'object') return { rendered: false, count: 0, category: null };
    const okSchema =
      (rvm.schema === 'argus.recommendation_view_model.v1' ||
        rvm.schema === 'argus.lodging_view_model.v1' ||
        rvm.schema === 'jarvis.recommendation_view_model.v1' ||
        rvm.schema === 'jarvis.lodging_view_model.v1') &&
      (rvm.emitted_by === 'A.R.G.U.S. PA Tool' || rvm.emitted_by === '3 AI Agent' || rvm.emitted_by === 'Jarvis II PA Tool');
    if (!okSchema) {
      finishOwnedSurface(captureRoundTripOwner(rvm.correlation_id), 'card', {outcome: 'unavailable', card: 'unavailable'});
      return { rendered: false, count: 0, category: null };
    }
    const category = String(rvm.category || (/^(?:argus|jarvis)\.lodging_view_model\.v1$/.test(String(rvm.schema || '')) ? 'lodging' : '') || '');
    if (category) recommendationModelsByCategory[mapRecCategoryToRail(category)] = rvm;
    const title =
      String(rvm.title || '').trim() ||
      (category === 'steakhouse'
        ? 'Steak houses'
        : category === 'lodging'
          ? 'Lodging options'
          : category === 'restaurant'
            ? 'Restaurants'
            : 'Recommendations');
    const dlg = ensureTravelMapDialog();
    if (!dlg) {
      finishOwnedSurface(captureRoundTripOwner(rvm.correlation_id), 'card', {outcome: 'unavailable', card: 'unavailable'});
      return { rendered: false, count: 0, category };
    }
    const section = ensureTravelRecommendationSection(dlg);
    if (!section) {
      finishOwnedSurface(captureRoundTripOwner(rvm.correlation_id), 'card', {outcome: 'unavailable', card: 'unavailable'});
      return { rendered: false, count: 0, category };
    }
    const cards = section.querySelector('#biggyTravelLodgingCards');
    const note = section.querySelector('#biggyTravelLodgingNote');
    const titleEl = section.querySelector('#biggyTravelRecTitle') || section.querySelector('.biggy-travel-lodging-title');
    if (!cards) {
      finishOwnedSurface(captureRoundTripOwner(rvm.correlation_id), 'card', {outcome: 'unavailable', card: 'unavailable'});
      return { rendered: false, count: 0, category };
    }
    if (titleEl) titleEl.textContent = title;
    dlg.hidden = false;
    dlg.classList.add('has-lodging');
    dlg.setAttribute('data-rec-category', category || '');
    const railKey = mapRecCategoryToRail(category || 'lodging');
    section.setAttribute('data-rec-category', railKey);
    if (rvm.available === false) {
      section.hidden = false;
      section.setAttribute('data-has-cards', '0');
      cards.innerHTML = '';
      if (note) {
        note.textContent =
          title + ' unavailable: ' + String(rvm.reason || 'no reliable public options');
      }
      if (typeof dlg.__biggySetActiveCategory === 'function') {
        dlg.__biggySetActiveCategory(railKey, { open: true });
      }
      finishOwnedSurface(captureRoundTripOwner(rvm.correlation_id), 'card', {outcome: 'unavailable', card: 'unavailable'});
      return { rendered: false, count: 0, category };
    }
    const options = Array.isArray(rvm.options) ? rvm.options : [];
    cards.innerHTML = '';
    let rendered = 0;
    options.slice(0, 5).forEach((opt) => {
      if (!opt || typeof opt !== 'object') return;
      const href = safeRecommendationHref(opt);
      if (!href) return;
      // Never show lodging-titled cards under a non-lodging category.
      if (category && category !== 'lodging') {
        const nm = String(opt.name || '');
        if (/\b(hotel|motel|lodging|inn)\b/i.test(nm) && !/\b(steak|grill|restaurant|dining)\b/i.test(nm)) {
          return;
        }
      }
      const card = el('a', 'biggy-lodging-card');
      card.href = href;
      card.target = '_blank';
      card.rel = 'noopener noreferrer';
      card.setAttribute('data-testid', 'biggy-recommendation-card');
      card.setAttribute('data-rec-category', category || '');
      const name = el('div', 'biggy-lodging-card-name');
      name.textContent = String(opt.name || title.slice(0, -1) || 'Option').slice(0, 96);
      const cue = el('div', 'biggy-lodging-card-cue');
      cue.textContent = String(opt.cue || 'Public listing').slice(0, 140);
      const src = el('div', 'biggy-lodging-card-source');
      src.textContent = String(opt.source_host || 'public source').slice(0, 80);
      card.appendChild(name);
      card.appendChild(cue);
      card.appendChild(src);
      cards.appendChild(card);
      rendered += 1;
    });
    section.hidden = rendered === 0;
    section.setAttribute('data-has-cards', rendered > 0 ? '1' : '0');
    if (note) {
      note.textContent =
        rendered > 0
          ? 'Public listings · availability not checked'
          : 'No safe public links to show';
    }
    const cardOwner = captureRoundTripOwner(rvm.correlation_id);
    if (rendered > 0) presentSurfaceWhenVisible(cardOwner, section, 'card', {useful: true, outcome: 'ready', card: 'rendered'});
    else finishOwnedSurface(cardOwner, 'card', {useful: false, outcome: 'empty', card: 'empty'});
    if (typeof dlg.__biggySetActiveCategory === 'function') {
      // Prefer recommendation category after cards land; Travel remains on the rail.
      dlg.__biggySetActiveCategory(railKey, { open: true });
    } else if (typeof dlg.__biggySetCollapsed === 'function') {
      dlg.__biggySetCollapsed(false);
    }
    return { rendered: rendered > 0, count: rendered, category };
  }

  function renderLodgingViewModel(lvm) {
    // Back-compat: lodging schema only when category is lodging.
    if (!lvm || typeof lvm !== 'object') return { rendered: false, count: 0, category: 'lodging' };
    if (lvm.schema === 'argus.recommendation_view_model.v1' || lvm.schema === 'jarvis.recommendation_view_model.v1') {
      return renderRecommendationViewModel(lvm);
    }
    const aliased = Object.assign({}, lvm, {
      category: 'lodging',
      title: 'Lodging options',
    });
    return renderRecommendationViewModel(aliased);
  }

  window.__biggyRenderLodgingViewModel = renderLodgingViewModel;
  window.__biggyRenderRecommendationViewModel = renderRecommendationViewModel;
  function cacheTripPlanViewModels(tvm) {
    if (!tvm || typeof tvm !== 'object' ||
        !['argus.trip_plan_view_model.v1', 'jarvis.trip_plan_view_model.v1'].includes(String(tvm.schema || '')) ||
        !['A.R.G.U.S. PA Tool', 'Jarvis II PA Tool'].includes(String(tvm.emitted_by || ''))) return [];
    const models = Array.isArray(tvm.categories) ? tvm.categories : [];
    models.forEach((model) => {
      if (model && typeof model === 'object' && model.category) {
        recommendationModelsByCategory[mapRecCategoryToRail(model.category)] = model;
      }
    });
    return models;
  }

  window.__biggyRenderTripPlanViewModel = function renderTripPlanViewModel(tvm) {
    const models = cacheTripPlanViewModels(tvm);
    if (!models.length) return { rendered: false, count: 0, category: null };
    const first = models.find((model) => model && model.category === 'lodging') || models.find((model) => model && model.available) || models[0];
    return first ? renderRecommendationViewModel(first) : { rendered: false, count: 0, category: null };
  };

  function isInGuiNowcoastRadarHref(href) {
    const value = String(href || '').trim();
    return value === 'radar://open' || value === 'radar://primary'
      || value === 'nowcoast://open' || value === 'nowcoast://primary';
  }

  function wireArgusGuiRadarActionLink(anchor, href) {
    if (!anchor) return;
    const value = String(href || '').trim();
    if (isInGuiNowcoastRadarHref(value)) {
      anchor.addEventListener('click', (event) => {
        event.preventDefault();
        openArgusNowcoastInGui();
      });
      return;
    }
    if (value === 'myradar://open' || value === 'myradar://primary') {
      anchor.addEventListener('click', (event) => {
        event.preventDefault();
        openArgusMyradarInGui();
      });
    }
  }

  function safeArgusVisualActionHref(value) {
    // Only allow known radar launcher contracts; generic radar:// opens NOAA NowCast in-GUI.
    const href = String(value || '').trim();
    if (isInGuiNowcoastRadarHref(href)) return href;
    if (href === 'myradar://open' || href === 'myradar://primary') return href;
    return '';
  }

  function renderVisualActionViewModel(vm) {
    if (!vm || typeof vm !== 'object') return false;
    if (!['argus.visual_action_view_model.v1', 'jarvis.visual_action_view_model.v1'].includes(String(vm.schema || '')) ||
        !['A.R.G.U.S. PA Tool', 'Jarvis II PA Tool'].includes(String(vm.emitted_by || ''))) {
      return false;
    }
    if (mapRecCategoryToRail(vm.category) !== 'weather') return false;
    const actionsIn = Array.isArray(vm.actions) ? vm.actions : [];
    const actions = actionsIn
      .map((item) => ({ label: String(item && item.label || '').trim(), href: safeArgusVisualActionHref(item && item.href) }))
      .filter((item) => item.label && item.href);
    if (!actions.length) return false;

    const dlg = ensureTravelMapDialog();
    if (!dlg) return false;
    const weatherZip = extractWeatherZip(vm.location_echo || vm.location || vm.zip || vm.postal_code);
    refreshWeatherPanel(dlg, weatherZip || savedWeatherZip(), { persist: !!weatherZip });
    const primaryHref = actions[0] && actions[0].href;
    const myradarBtn = dlg.querySelector('#biggyWeatherMyradarBtn');
    if (myradarBtn && primaryHref && String(primaryHref).startsWith('myradar://')) {
      myradarBtn.dataset.myradarHref = primaryHref;
    }
    const actionBox = dlg.querySelector('#biggyTravelMapActions');
    const note = dlg.querySelector('#biggyTravelMapNote');
    if (!actionBox) return false;
    actionBox.innerHTML = '';
    actionBox.setAttribute('data-action-category', 'weather');
    actions.forEach((item) => {
      const a = document.createElement('a');
      a.className = 'biggy-travel-nav-btn';
      a.href = item.href;
      a.textContent = item.label;
      if (isInGuiNowcoastRadarHref(item.href)) {
        a.setAttribute('data-testid', item.href === 'radar://primary' || item.href === 'nowcoast://primary'
          ? 'biggy-weather-nowcoast-primary'
          : 'biggy-weather-nowcoast-secondary');
        a.setAttribute('title', 'Opens NOAA NowCast in ARGUS');
      } else {
        a.setAttribute('data-testid', item.href === 'myradar://primary' ? 'biggy-weather-myradar-primary' : 'biggy-weather-myradar-secondary');
        a.setAttribute('title', 'Opens MyRadar in ARGUS after you click');
      }
      wireArgusGuiRadarActionLink(a, item.href);
      actionBox.appendChild(a);
    });
    if (note) {
      note.textContent = String(
        vm.notice || (actions.some((item) => isInGuiNowcoastRadarHref(item.href))
          ? 'NowCast opens the in-GUI NOAA map below the top rail.'
          : 'Local radar action · opens only after you click it.'),
      );
    }
    if (typeof dlg.__biggySetActiveCategory === 'function') {
      dlg.__biggySetActiveCategory('weather', { open: true });
    } else if (typeof dlg.__biggySetCollapsed === 'function') {
      dlg.__biggySetCollapsed(false);
    }
    return true;
  }

  window.__biggyRenderVisualActionViewModel = renderVisualActionViewModel;

  function isUsableTravelVisual(vm, kind) {
    if (!vm || typeof vm !== 'object' || vm.available === false) return false;
    if (kind === 'recommendation' || kind === 'lodging') {
      return Array.isArray(vm.options) && vm.options.length > 0;
    }
    if (kind === 'trip') {
      return Array.isArray(vm.categories) && vm.categories.some((model) =>
        isUsableTravelVisual(model, 'recommendation'));
    }
    if (kind === 'action') {
      return Array.isArray(vm.actions) && vm.actions.length > 0;
    }
    return true;
  }

  function shouldDeferTravelHandoffForPendingUser(messages) {
    const list = Array.isArray(messages) ? messages : (typeof S !== 'undefined' && S && S.messages) || [];
    if (!list.length) return false;
    const last = list[list.length - 1];
    return !!(last && last.role === 'user' && last._pending);
  }
  window.__biggyShouldDeferTravelHandoffForPendingUser = shouldDeferTravelHandoffForPendingUser;

  // A newly requested route owns an empty workspace until its own result arrives.
  // Invalidate asynchronous old renders too; hiding alone lets them reopen later.
  let pendingTravelRequestKey = '';
  function beginTravelRequest(text, requestKey) {
    if (!/\b(map|route|directions)\b/i.test(String(text || ''))) return false;
    const key = String(requestKey || text);
    if (key !== pendingTravelRequestKey) {
      pendingTravelRequestKey = key;
      invalidateTravelVisuals();
    }
    return true;
  }
  window.__biggyBeginTravelRequest = beginTravelRequest;

  async function handoffTravelVisualsFromMessages(messages, correlationId, options) {
    const pendingList = Array.isArray(messages) ? messages : (typeof S !== 'undefined' && S && S.messages) || [];
    const pendingUser = pendingList[pendingList.length - 1];
    if (pendingUser && pendingUser.role === 'user' && beginTravelRequest(
      pendingUser.content, pendingUser._correlation_id || pendingUser.timestamp || pendingUser.content)) return false;
    if (shouldDeferTravelHandoffForPendingUser(messages)) return false;
    const opts = options && typeof options === 'object' ? options : {};
    const liveCompletion = !!opts.liveCompletion;
    if (!liveCompletion && window.__biggyBootHydrationPhase) return false;
    const list = Array.isArray(messages) ? messages : (typeof S !== 'undefined' && S && S.messages) || [];
    const corrFilter = correlationId ? String(correlationId) : '';
    for (let i = list.length - 1; i >= 0; i--) {
      const m = list[i];
      if (!m || m.role !== 'assistant' || m.ask_argus_pending || m.ask_jarvis_pending) continue;
      if (corrFilter && String(m._correlation_id || '') !== corrFilter) continue;
      const corr = String(correlationId || m._correlation_id || window.__askArgusActiveCorrelation || '');
      if (corr && corr === dismissedTravelCorrelation) return true;
      if (corr) window.__askArgusActiveCorrelation = corr;
      const mvm = m.route_display === 'olympus' ? null : m.map_view_model;
      // Only an exact live completion can yield an open OLYMPUS frame to the
      // original travel pane. History hydration may render evidence behind it.
      const sid = currentHermesSessionId();
      if (liveCompletion && corrFilter && m._correlation_id === corrFilter
          && mvm?.available === true && document.getElementById('biggyNativePanel')) {
        const stillCurrent = () => {
          if (currentHermesSessionId() !== sid || document.hidden || isHomeDismissedTurn(list, sid)) return false;
          const rows = (typeof S !== 'undefined' && S && S.messages) || list;
          const latest = rows.at(-1);
          return latest?.role === 'assistant' && latest._correlation_id === corrFilter;
        };
        if (stillCurrent()) await window.biggyNativeInstrument?.revealTravel(stillCurrent);
        if (!stillCurrent()) return false;
      }
      const rvm = m.recommendation_view_model;
      const tpm = m.trip_plan_view_model;
      const lvm = m.lodging_view_model;
      const avm = m.visual_action_view_model;
      const weatherBriefing = m.weather_briefing;
      const radarViewModel = m.radar_view_model;
      const calendarEvidence = m.calendar_evidence && typeof m.calendar_evidence === 'object'
        ? m.calendar_evidence
        : null;
      const hasCalendarEvidence = !!(calendarEvidence
        && Number.isFinite(Number(calendarEvidence.event_count)));
      const hasGulfStormBriefing = isGulfStormBriefing(weatherBriefing);
      const hasVisual = [
        isUsableTravelVisual(mvm, 'map'),
        isUsableTravelVisual(rvm, 'recommendation'),
        isUsableTravelVisual(tpm, 'trip'),
        isUsableTravelVisual(lvm, 'lodging'),
        isUsableTravelVisual(avm, 'action'),
        hasGulfStormBriefing || isUsableTravelVisual(weatherBriefing, 'weather'),
        radarViewModel && typeof radarViewModel === 'object' && radarViewModel.available !== false,
        hasCalendarEvidence,
      ].some(Boolean);
      // Only the latest completed assistant turn is eligible.  Do not walk
      // back through history: a RAG result must never resurrect travel cards.
      if (!hasVisual) {
        // A completed corpus/document response owns the right-hand workspace
        // even when retrieval failed and produced no citation.  Close and
        // invalidate any older travel generation so an asynchronous Mapbox
        // completion cannot reopen the prior trip over this RAG turn.
        if (isGalaxyTraceEligibleMessage(m) || m.document_route
            || m.active_document_review || m.engineering_rag_answer
            || m.jarvis_ii_generic_rag_vnext) {
          invalidateTravelVisuals();
        }
        // A completed A.R.G.U.S. turn with no usable visual owns an empty
        // workspace. Never retain a previous trip's title, map, or cards.
        if (m.argus_response || m.ask_argus_hard_bind || m.ask_jarvis_hard_bind) {
          invalidateTravelVisuals();
        }
        return true;
      }

      // A travel/action response owns the dock, never the corpus graph.  An
      // earlier document trace must be cleared before the new cards render.
      // Clear every prior category and invalidate in-flight Mapbox work before
      // hydrating this generation, so route identity and card body change as
      // one transaction rather than mixing two trips.
      const hydrationKey = travelHydrationIdentity(currentHermesSessionId(), corr, m);
      if (hydrationKey === travelHydrationKey && mvm && (staticMapImage || mapRenderPromise)) {
        // Speech/progress polling rehydrates the same saved result. Preserve
        // the image, zoom and selected category instead of clearing the dock.
        return true;
      }
      if (hydrationKey !== travelHydrationKey) {
        invalidateTravelVisuals();
        travelHydrationKey = hydrationKey;
      }
      clearRagTrace();

      const calendarDialog = calendarEvidence ? ensureTravelMapDialog() : null;
      if (calendarDialog) setCalendarConflictEvidence(calendarDialog, calendarEvidence);

      let recInfo = { rendered: false, count: 0, category: null };
      let visualActionOk = false;
      let nowcoastAutoOpenRequired = false;
      let nowcoastAutoOpenOk = null;
      const nowcoastOpenGuard = {
        sessionId: currentHermesSessionId(),
        epoch: typeof liveTurn !== 'undefined' && liveTurn ? liveTurn.serial() : undefined,
        homeDismissed: isHomeDismissedTurn(list, currentHermesSessionId()),
      };
      try {
        // A trip package owns every category on the right rail.  Cache all of
        // them even when the response also carries a preferred recommendation
        // model; otherwise only Lodging survives hydration and the remaining
        // category buttons incorrectly appear empty.
        const tripModels = tpm && typeof tpm === 'object' ? cacheTripPlanViewModels(tpm) : [];
        if (rvm && typeof rvm === 'object') {
          recInfo = renderRecommendationViewModel(rvm) || recInfo;
        } else if (tripModels.length) {
          recInfo = window.__biggyRenderTripPlanViewModel(tpm) || recInfo;
        } else if (lvm && typeof lvm === 'object') {
          recInfo = renderLodgingViewModel(lvm) || recInfo;
        }
        if (avm && typeof avm === 'object') {
          visualActionOk = renderVisualActionViewModel(avm);
        }
        if (weatherBriefing && typeof weatherBriefing === 'object') {
          const dlg = ensureTravelMapDialog();
          if (hasGulfStormBriefing) {
            renderArgusGulfStormBriefing(dlg, weatherBriefing, radarViewModel);
            if (shouldAutoOpenNowcoastDialog(radarViewModel, corr, liveCompletion)) {
              nowcoastAutoOpenRequired = true;
              nowcoastAutoOpenOk = await tryLiveNowcoastAutoOpen(
                radarViewModel,
                corr,
                liveCompletion,
                nowcoastOpenGuard,
              );
            }
          } else {
            const explicitZip = extractWeatherZip(weatherBriefing.location_echo);
            const zipOverride = explicitZip
              || extractWeatherZip(weatherBriefing.currents && weatherBriefing.currents.location)
              || savedWeatherZip();
            if (!renderArgusWeatherBriefing(dlg, weatherBriefing)) {
              refreshWeatherPanel(dlg, zipOverride, { persist: !!explicitZip });
            }
          }
          if (dlg && typeof dlg.__biggySetActiveCategory === 'function') {
            dlg.__biggySetActiveCategory('weather', { open: true });
          }
          visualActionOk = nowcoastAutoOpenRequired ? !!nowcoastAutoOpenOk : true;
        } else if (radarViewModel && typeof radarViewModel === 'object') {
          const dlg = ensureTravelMapDialog();
          renderGulfRadarPanel(dlg, radarViewModel);
          if (shouldAutoOpenNowcoastDialog(radarViewModel, corr, liveCompletion)) {
            nowcoastAutoOpenRequired = true;
            nowcoastAutoOpenOk = await tryLiveNowcoastAutoOpen(
              radarViewModel,
              corr,
              liveCompletion,
              nowcoastOpenGuard,
            );
          }
          if (dlg && typeof dlg.__biggySetActiveCategory === 'function') {
            dlg.__biggySetActiveCategory('weather', { open: true });
          }
          visualActionOk = nowcoastAutoOpenRequired ? !!nowcoastAutoOpenOk : true;
        }
        if (calendarDialog && !mvm && !rvm && !tpm && !lvm && !avm && !weatherBriefing) {
          if (typeof calendarDialog.__biggySetActiveCategory === 'function') {
            calendarDialog.__biggySetActiveCategory('calendar', { open: true });
          }
          refreshOperatorPanel(calendarDialog, 'calendar');
          visualActionOk = true;
        }
      } catch (error) {
        console.error('[biggy] recommendation card hydration failed', error);
      }

      const sendAck = (mapOk) => {
        const dlg = document.getElementById('biggyTravelMapDialog');
        const noaaVisible = nowcoastDialogVisible();
        const noaaDelivery = !!nowcoastAutoOpenRequired;
        const mapRendered = noaaDelivery
          ? !!(nowcoastAutoOpenOk && noaaVisible)
          : !!mapOk;
        const terminalFailed = !!(corr && nowcoastAutoOpenTerminalFailed.has(corr));
        postRenderAck({
          correlation_id: corr,
          map_rendered: mapRendered,
          error: !mapRendered && mvm && !noaaDelivery
            ? String(dlg?.querySelector('#biggyTravelMapNote')?.textContent || 'map_not_rendered') : null,
          recommendations_rendered: !!recInfo.rendered,
          recommendation_card_count: recInfo.count || 0,
          category: recInfo.category || (visualActionOk ? 'weather' : null),
          visual_actions_rendered: visualActionOk,
          delivery_surface: noaaDelivery ? 'noaa_nowcoast_dialog' : null,
          nowcoast_dialog_visible: noaaVisible,
          layout_slot: noaaDelivery ? 'noaa_nowcoast_dialog' : 'docked_landing_panel',
          overlay_dialog: noaaDelivery,
          displaces_conversation: false,
          panel_visible: !!(dlg && !dlg.hidden),
          panel_collapsed: !!(dlg && dlg.classList.contains('is-collapsed')),
          dialog_visible: noaaDelivery ? noaaVisible : false,
          nowcoast_open_failed: noaaDelivery && !nowcoastAutoOpenOk && !nowcoastDeliverySatisfied(corr),
          nowcoast_open_terminal: terminalFailed,
        });
      };

      if (mvm && typeof mvm === 'object') {
        // Mapbox/WebGL may take seconds to initialize.  Start it after the card
        // DOM and category cache exist, but do not make completion hydration,
        // PTT release, or the visible cards wait for the map promise.
        Promise.resolve(renderMapViewModel(mvm)).then((mapOk) => {
          sendAck(!!mapOk);
        }).catch((error) => {
          console.error('[biggy] map card hydration failed', error);
          sendAck(false);
        });
      } else {
        sendAck(false);
      }
      if (nowcoastAutoOpenRequired && nowcoastMapDeliveryBlocksPttHydration(corr)) return false;
      return true;
    }
    return false;
  }

  window.__biggyHandoffTravelVisualsFromMessages = handoffTravelVisualsFromMessages;

  function activeSessionCompletionSignature(sessionId, session, messages) {
    const latest = [...messages].reverse().find((message) => message
      && message.role === 'assistant'
      && !(message.ask_argus_pending || message.ask_jarvis_pending));
    if (!latest) return '';
    const visualKinds = [
      latest.map_view_model && 'map',
      latest.recommendation_view_model && 'recommendation',
      latest.trip_plan_view_model && 'trip',
      latest.lodging_view_model && 'lodging',
      latest.visual_action_view_model && 'action',
      latest.weather_briefing && 'weather',
    ].filter(Boolean).join(',');
    return [
      sessionId,
      Number(latest.timestamp || session.updated_at || 0),
      String(latest._correlation_id || ''),
      String(latest.content || '').length,
      visualKinds,
    ].join('|');
  }

  async function reconcileActiveBiggySessionCompletion({ force = false, primeOnly = false, early = false } = {}) {
    // Completion polling follows the active conversation; it must not undo clean HOME boot
    // by restoring a saved routing pointer. Explicit Workspace recovery remains available.
    const sid = currentHermesSessionId();
    if (!isValidSessionId(sid) || activeSessionReconcileInFlight) return false;
    activeSessionReconcileInFlight = true;
    let settled = false;
    try {
      const response = await fetch(
        `/api/session?session_id=${encodeURIComponent(sid)}&messages=1&msg_limit=24&resolve_model=0`,
        { credentials: 'same-origin', cache: 'no-store', headers: { 'X-Biggy-Completion-Reason': 'glass-reconcile' } },
      );
      if (response.status === 404) {
        if (currentHermesSessionId() === sid) forgetUnavailableGuiSession(sid, { notify: false });
        return false;
      }
      if (!response.ok) return false;
      const payload = await response.json();
      if (currentHermesSessionId() !== sid) return false;
      const session = payload && payload.session;
      const messages = session && Array.isArray(session.messages) ? session.messages : null;
      if (!messages || session.active_stream_id || session.pending_user_message) return false;
      if (regressesPhysicalPresentation(sid, messages)) return false;
      settled = true;
      if (isHomeDismissedTurn(messages, sid)) return false;
      const signature = activeSessionCompletionSignature(sid, session, messages);
      if (!signature || (!force && signature === activeSessionReconcileSignature)) return false;
      activeSessionReconcileSignature = signature;
      // Persisted conversation history is not a startup command. Prime the
      // completion watermark without resurrecting its old visual cards.
      if (primeOnly || window.__biggyBootHydrationPhase) return false;
      if (!primeOnly) adoptServerLiveTurn(messages, sid);
      const accepted = liveTurn.accept(messages, liveTurn.serial());
      if (accepted.stale || !accepted.messages.length) {
        try {
          if (typeof S !== 'undefined' && S && S.session && S.session.session_id === sid) {
            S.messages = messages;
          }
        } catch (_) {}
        renderArgusConversationLane();
        return false;
      }
      completionMessages = accepted.messages;
      completionMessagesSessionId = sid;
      persistGuiSessionId(sid);
      const lane = ensureArgusConversationLane();
      if (lane) delete lane.dataset.homeHidden;

      // A dropped SSE completion must not leave a settled server turn looking
      // permanently busy on glass. Reconcile only after server truth says the
      // session has no active stream or pending owner message.
      try {
        if (typeof S !== 'undefined' && S && S.session && S.session.session_id === sid) {
          S.messages = messages;
          S.activeStreamId = null;
          S.session.active_stream_id = null;
          S.session.pending_user_message = null;
          if (typeof INFLIGHT !== 'undefined') delete INFLIGHT[sid];
          if (typeof clearInflightState === 'function') clearInflightState(sid);
          if (typeof clearOptimisticSessionStreaming === 'function') clearOptimisticSessionStreaming(sid);
          if (typeof setBusy === 'function') setBusy(false); else S.busy = false;
          if (typeof updateSendBtn === 'function') updateSendBtn();
          if (typeof renderMessages === 'function') renderMessages();
          if (typeof renderSessionList === 'function') void renderSessionList();
        }
      } catch (_) {}

      renderArgusConversationLane();
      const latestAssistant = [...messages].reverse().find((message) => message
        && message.role === 'assistant'
        && !(message.ask_argus_pending || message.ask_jarvis_pending));
      if (!isUsableTravelVisual(latestAssistant?.map_view_model, 'map')) {
        // A current committed GUI receipt must not immediately erase its own
        // filter card. This only retains an existing view; history cannot open it.
        const filterDock = document.getElementById('biggyTravelMapDialog');
        const owner = filterDock?.__biggyFilterOwner;
        const timing = latestAssistant?.voice_timing;
        const filterShown = !!filterDock && filterDock.dataset.activeCategory === 'filter'
          && !filterDock.hidden && !filterDock.classList.contains('is-collapsed');
        // A filter Biggy opened by voice has no typed receipt row; keep it while its page receipt is recent.
        const recentOwner = !!owner && owner.session_id === sid && Number.isFinite(owner.at) && Date.now() - owner.at < 120000;
        const preserveFilter = filterShown && (recentOwner || !!owner && owner.session_id === sid
          && owner.request_id === timing?.request_id
          && latestAssistant.backend === 'gui_fast_path'
          && timing.lane === 'gui_fast_path' && timing.action === 'galaxy_filter_open'
          && timing.state === 'committed');
        invalidateTravelVisuals({ preserveFilter });
      }
      if (latestAssistant && isGalaxyTraceEligibleMessage(latestAssistant)
          && galaxyTraceCitation(latestAssistant)) {
        window.__biggyHandleDocumentResult(latestAssistant);
        return true;
      }
      return await handoffTravelVisualsFromMessages(messages);
    } catch (error) {
      try { console.warn('[biggy] active session completion reconcile will retry', error); } catch (_) {}
      return false;
    } finally {
      activeSessionReconcileInFlight = false;
      if (early && !settled) activeSessionReconcileTickConsumed = false;
    }
  }

  window.__biggyReconcileActiveSessionCompletion = reconcileActiveBiggySessionCompletion;

  // Core has returned: take the next reconcile fetch now instead of on the tick.
  // A fetch that finds the session settled stands in for the next tick.
  window.__biggyReconcileActiveSessionCompletionEarly = (sid) => {
    if (!isValidSessionId(sid) || sid !== currentHermesSessionId() || activeSessionReconcileInFlight) return false;
    activeSessionReconcileTickConsumed = true;
    reconcileActiveBiggySessionCompletion({ early: true }).catch(() => {});
    return true;
  };

  function installActiveSessionCompletionReconciler() {
    if (activeSessionReconcileTimer) clearInterval(activeSessionReconcileTimer);
    setTimeout(() => {
      reconcileActiveBiggySessionCompletion({ force: true, primeOnly: true }).catch(() => {});
    }, 600);
    // This local, low-frequency safety path closes the gap left by a dropped
    // normal-chat SSE completion. PTT and direct-response hooks remain the
    // fast path; every path converges on the persisted session as truth.
    activeSessionReconcileTimer = setInterval(() => {
      if (activeSessionReconcileTickConsumed) { activeSessionReconcileTickConsumed = false; return; }
      reconcileActiveBiggySessionCompletion().catch(() => {});
    }, 2500);
  }

  async function scanMessagesForMapModel() {
    // Direct links to a saved OpenCode conversation retain its transcript.
    // HOME still clears visuals when explicitly selected by the user.
    if (initialOpenCodeHistoryId && currentHermesSessionId() === initialOpenCodeHistoryId
        && typeof S !== 'undefined' && S.session?.agent_runtime === 'opencode') return;
    // Boot/refresh must land on HOME — never replay persisted travel/RAG cards.
    presentBiggyCleanHomeVisuals({
      markHomeDismissed: true,
      lockHistoricalHydration: true,
      preserveCompletionTranscript: false,
    });
  }

  function applyShell() {
    const mainChat = document.getElementById('mainChat');
    if (!mainChat) return false;
    window.__biggyBootHydrationPhase = true;
    document.body.classList.add(BODY_CLASS);
    if (!customElements.get('argus-cockpit-pet') && !document.getElementById('argusCockpitObjectRuntime')) {
      const objectScript = document.createElement('script');
      objectScript.id = 'argusCockpitObjectRuntime';
      objectScript.src = `/static/argus-cockpit-pet-poc.js?v=${BUILD_ID}&layout=model-readout-strata-20261204`;
      objectScript.onerror = () => {
        objectScript.remove();
        if (document.getElementById('argusOrbLoadRetry')) return;
        const retry = document.createElement('button');
        retry.id = 'argusOrbLoadRetry';
        retry.textContent = 'Orb unavailable — retry';
        retry.setAttribute('role', 'alert');
        retry.addEventListener('click', () => { retry.remove(); applyShell(); });
        mainChat.appendChild(retry);
      };
      document.head.appendChild(objectScript);
    }
    // Apply IWO + native-transcript suppression in the same turn so HOME/init
    // cannot flash the central Hermes message column before the lane exists.
    mainChat.classList.add(IWO_CLASS);
    mainChat.classList.add('biggy-conversation-lane-owns');
    const bootShell = mainChat.querySelector('.messages-shell');
    if (bootShell) bootShell.setAttribute('aria-hidden', 'true');
    document.querySelectorAll('.biggy-brand-header').forEach((node) => node.remove());
    document.querySelectorAll('.biggy-argus-reactor').forEach((node) => node.remove());
    document.querySelectorAll('.biggy-composer-controls').forEach((node) => node.remove());
    document.querySelectorAll('.biggy-fleet-strip').forEach((node) => node.remove());
    document.querySelectorAll('.biggy-cockpit-strip').forEach((node) => node.remove());
    document.querySelectorAll('.biggy-top-rail-group').forEach((node) => node.remove());
    document.querySelectorAll('.biggy-pa-toggle').forEach((node) => node.remove());
    document.querySelectorAll('.biggy-right-cockpit-controls').forEach((node) => node.remove());
    mainChat.querySelectorAll('.biggy-argus-rag-overview').forEach((node) => node.remove());
    mainChat.querySelectorAll('.biggy-argus-conversation-lane').forEach((node) => node.remove());
    if (conversationLaneTimer) {
      clearInterval(conversationLaneTimer);
      conversationLaneTimer = null;
    }
    conversationLaneRenderQueued = false;
    pttInstalled = false;
    // Keep first paint to the starfield.  The RAG control is the only code
    // path that instantiates the graph, so a closed RAG state cannot flash a
    // spinning Galaxy or consume the tablet's WebGL budget during boot.
    clearBiggyV6World(mainChat);
    installStaticStarfield(mainChat);
    ensureArgusRagOverview(mainChat);
    const header = makeHeader();
    mainChat.insertBefore(header, mainChat.firstChild);
    const reactorDock = makeReactorDock();
    const modelStatus = header.querySelector('.biggy-brand-status');
    if (modelStatus) reactorDock.appendChild(modelStatus);
    const composer = document.getElementById('composerWrap');
    installPromptInlineControls();
    if (composer) composer.appendChild(reactorDock);
    else header.insertAdjacentElement('afterend', reactorDock);
    buildReactorHud();
    installPttBridge(header);
    installCockpitStrip(header);
    installArgusBridge(header);
    installRagTraceObserver();
    purgeOwnerAckArtifacts();
    installBiggyVoiceLabels();
    installBiggyV6VoiceController();
    installSmedleyAudioPolicy();
    installGreetingAck();
    installDocumentTitle();
    installComposerBranding();
    installFleetStrip();
    installHermesStrip(mainChat);
    syncBiggyHermesPanelClose();
    installArgusConversationLane(mainChat);
    installSettingsSessionControls();
    installBiggyDeckLayoutObserver(mainChat);
    scheduleBiggySharedCenterline();
    setTimeout(scheduleBiggySharedCenterline, 350);
    forceChromeLabels();
    installArgusResponseLabels();
    removeCaduceus();
    updateIdentityChip();
    ensureTravelMapDialog();
    installPaRailToggle(mainChat);
    if (!document.getElementById('biggyBrainLearningRuntime')) {
      const learning = document.createElement('script');
      learning.id = 'biggyBrainLearningRuntime';
      learning.src = `/static/brain-cognitive-adapter.js?v=${BUILD_ID}-4b7ff7fe7fcfb068`;
      learning.onerror = () => learning.remove();
      document.head.appendChild(learning);
    }
    if (window.BiggyPets) window.BiggyPets.mount(document.getElementById('biggyPromptDeck'));
    else if (!document.getElementById('biggyPetsRuntime')) {
      const css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = `/static/biggy-pets.css?v=${BUILD_ID}-rag-visibility-v1`;
      document.head.appendChild(css);
      const script = document.createElement('script');
      script.id = 'biggyPetsRuntime';
      script.src = `/static/biggy-pets.js?v=${BUILD_ID}-brain-source-e42ebb897536e4d8-phantom1-ani13b73b8e`;
      script.onload = () => window.BiggyPets?.mount(document.getElementById('biggyPromptDeck'));
      script.onerror = () => script.remove();
      document.head.appendChild(script);
    }
    if (typeof window.closeWorkspacePanel === 'function') window.closeWorkspacePanel();
    installActiveSessionCompletionReconciler();
    void scanMessagesForMapModel();
    return true;
  }

  async function tryStart() {
    if (started) return;
    await refreshIdentity();
    if (!isBiggyInstance()) return;
    if (!applyShell()) {
      setTimeout(() => { tryStart().catch(() => {}); }, 100);
      return;
    }
    started = true;
    document.body.dataset.biggyShellReady = "true";
    installGuiDiagnostics();
    installDiagnosticsHotkey();
    // The ARGUS landing is intentionally sessionless. Native Hermes creates
    // or loads a conversation only after explicit operator action; restoring
    // Biggy's private session key here caused a second, competing boot.
    refreshGuiDiagnostics();
    await refreshIdentity();
    if (identityTimer) clearInterval(identityTimer);
    identityTimer = setInterval(() => {
      refreshIdentity().catch(() => {});
      refreshGuiDiagnostics();
    }, 15000);
    if (diagTimer) clearInterval(diagTimer);
    diagTimer = setInterval(() => refreshGuiDiagnostics(), 3000);
    if (ragWorldTimer) clearInterval(ragWorldTimer);
    ragWorldTimer = setInterval(() => { pollRagWorldState().catch(() => {}); }, 5000);
  }

  function start() {
    tryStart().catch(() => {});
    setInterval(syncBiggyOrbActivity, 1000);
    // A typed send starts a turn before the next orb tick; pick it up promptly.
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && !event.shiftKey && event.target?.id === 'msg') setTimeout(syncBiggyOrbActivity, 250);
    }, true);
    document.addEventListener('click', (event) => {
      if (event.target?.closest?.('#btnSend')) setTimeout(syncBiggyOrbActivity, 250);
    }, true);
  }

  window.addEventListener('resize', () => {
    scheduleBiggySharedCenterline();
    scheduleArgusConversationLaneBoundary();
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, { once: true });
  } else {
    start();
  }
})();

// Planner links in PA replies open inside the authenticated GUI.
document.addEventListener('click',event=>{
 const link=event.target.closest?.('a');if(!link)return;
 let url;try{url=new URL(link.href);}catch{return;}
 if(url.origin!==location.origin||url.pathname!=='/static/office-planner/index.html')return;
 event.preventDefault();const modal=document.createElement('dialog');modal.setAttribute('aria-label','Review PA task');modal.style.cssText='width:min(900px,94vw);height:88vh;background:#071118;color:#d9e9ed;padding:12px;border:1px solid #305360';
 const close=document.createElement('button');close.textContent='Return to conversation';close.onclick=()=>modal.close();const frame=document.createElement('iframe');frame.title='PA task review';frame.src=url.pathname+url.search;frame.style.cssText='width:100%;height:calc(100% - 40px);border:0';modal.append(close,frame);modal.addEventListener('close',()=>modal.remove());document.body.append(modal);modal.showModal();
});

// Owner-requested Home coordination viewer; independent of the composer session.
(() => {
  if (document.getElementById('biggyLiveDialogLoader')) return;
  const script = document.createElement('script');
  script.id = 'biggyLiveDialogLoader';
  script.src = '/static/biggy-live-dialog.js?v=b5176f4a7a0f8ba2';
  script.addEventListener('load', () => {
    const adapter = document.createElement('script');
    adapter.id = 'chiefLiveDialogAdapter';
    adapter.src = '/static/chief-live-dialog-adapter.js?v=562656033e099feb';
    const provider = document.createElement('script');
    provider.id = 'chiefGuiPageProvider';
    provider.src = '/static/chief-gui-page-provider.js?v=80543933a32e8343';
    const duet = document.createElement('script');
    duet.id = 'chiefDuetAdapter';
    duet.src = '/static/chief-duet-adapter.js?v=349c3e4449589557';
    // Duet first: once it is in, the GPT Dot adapter stands down (no Dot connection attempts). If it fails to load, the Dot path is the fallback.
    provider.addEventListener('load', () => document.head.appendChild(adapter), {once:true});
    for (const name of ['load', 'error']) duet.addEventListener(name, () => { if (!provider.isConnected) document.head.appendChild(provider); }, {once:true});
    document.head.appendChild(duet);
  }, {once:true});
  document.head.appendChild(script);
})();

/* Owner-authorized Settings worker/project monitor, 2026-10-29. */
import("/static/paperclip-monitor/live-monitor.js?v=20261113-pc-home-15").catch(error=>console.warn("Workers monitor unavailable",error));

;(()=>{const script=document.createElement('script');script.src='/static/biggy-dialogue-pane.js?v=20261202vol75a';document.head.append(script);})();
