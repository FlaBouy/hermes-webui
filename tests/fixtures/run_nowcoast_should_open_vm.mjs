/**
 * Production ArgusNowcoastMap.open shouldOpen guard — never calls close on stale.
 * Usage: node run_nowcoast_should_open_vm.mjs
 */
import fs from 'fs';
import vm from 'vm';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const mapPath = path.resolve(__dirname, '../../static/argus-nowcoast-map.js');
const mapSrc = fs.readFileSync(mapPath, 'utf8');
const openStart = mapSrc.indexOf('function open(options)');
const openEnd = mapSrc.indexOf('global.ArgusNowcoastMap', openStart);
if (openStart < 0 || openEnd < 0) throw new Error('open() extract failed');
const openFn = mapSrc.slice(openStart, openEnd);

const sandbox = {
  console,
  document: {
    querySelector: () => null,
    head: { appendChild: () => {} },
    addEventListener: () => {},
  },
  window: { addEventListener: () => {} },
  location: { origin: 'http://127.0.0.1:8790' },
  setTimeout,
  clearTimeout,
  Promise,
  closeCalls: 0,
  showCalls: 0,
  initMapCalls: 0,
  allowOpen: true,
};

function installMapApi() {
  const stubs = `
    let dialogEl = null;
    function ensureDialog() {
      if (!dialogEl) {
        dialogEl = { hidden: true, querySelector: (sel) => ({ classList: {} }), classList: {} };
      }
      return dialogEl;
    }
    function positionBelowTopRail() {}
    function toggleSidePanel() {}
    function setStatus() {}
    function setLoading() {}
    function ensureLeaflet() { return Promise.resolve(); }
    function fetchCatalog() { return Promise.resolve({ ok: true }); }
    function initMap() { sandbox.initMapCalls += 1; return {}; }
    function closeDialog() { sandbox.closeCalls += 1; if (dialogEl) dialogEl.hidden = true; }
    ${openFn}
    sandboxOpen = open;
  `;
  vm.createContext(sandbox);
  vm.runInContext(stubs, sandbox, { filename: 'nowcoast-open-guard.js' });
}

async function run() {
  installMapApi();
  sandbox.allowOpen = false;
  sandbox.closeCalls = 0;
  sandbox.initMapCalls = 0;
  const blockedBeforeShow = await sandbox.sandboxOpen({
    radarVm: {},
    shouldOpen: () => sandbox.allowOpen,
  });
  const afterBlock = { blockedBeforeShow, closeCalls: sandbox.closeCalls, initMapCalls: sandbox.initMapCalls };

  sandbox.allowOpen = true;
  let gate = 0;
  const blockedAfterCatalog = await sandbox.sandboxOpen({
    radarVm: {},
    shouldOpen: () => {
      gate += 1;
      return gate < 2;
    },
  });
  return {
    afterBlock,
    blockedAfterCatalog,
    closeCallsFinal: sandbox.closeCalls,
    initMapCallsFinal: sandbox.initMapCalls,
  };
}

run().then((out) => console.log(JSON.stringify(out))).catch((err) => {
  console.error(err);
  process.exit(1);
});
