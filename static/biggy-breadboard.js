import articleIndex from "./biggy-breadboard-doc-index.js";
import { showSchematic } from "./biggy-breadboard-schematic.js?v=4";
import { openBreadboard as openFixture } from "./biggy-breadboard-fixture.js";
// A remote browser's loopback belongs to the client. Use the private station
// origin when Biggy itself is reached through its HTTPS tailnet name.
const engine = location.protocol === "https:" && location.hostname === "smedley.tail061f03.ts.net"
  ? "https://smedley.tail061f03.ts.net:19443"
  : "http://127.0.0.1:19437";
const channel = "hephaestus-breadboard-v1";
export function openBreadboard(trigger) {
  const d = document.createElement("dialog");
  d.className = "bbx-station";
  d.setAttribute("aria-labelledby", "bbx-title");
  d.innerHTML = `<header><h2 id="bbx-title">Arduino Breadboard Station</h2><nav aria-label="Station views"><button data-mode="bench" aria-pressed="true">Workbench</button><button data-mode="drawing" aria-pressed="false">Schematic</button><button data-mode="help" aria-pressed="false">Help</button></nav><div class="bbx-actions"><button data-fixture>LED fixture</button><a href="${engine}/corresponding-source.tar.gz" download>Engine source</a><button data-close>Close</button></div></header><div class="bbx-message" role="status" hidden></div><div class="bbx-viewport"><iframe title="Interactive circuit and Arduino sketch" allow="serial 'none'; usb 'none'; microphone 'none'; camera 'none'" sandbox="allow-scripts allow-same-origin allow-downloads allow-forms allow-modals"></iframe><div class="bbx-drawing" hidden></div><section class="bbx-help" aria-label="Station help" hidden><nav aria-label="Documentation shortcuts"><strong>Offline manual</strong><button data-doc="circuit-editor/wiring/">Wiring</button><button data-doc="parts/gallery/">Parts</button><button data-doc="getting-started/plans/">Pro features</button><select aria-label="Help for a circuit part"><option value="">Help for a circuit part…</option></select></nav><iframe title="Velxio documentation" sandbox="allow-scripts allow-same-origin"></iframe></section></div>`;
  const q = (s) => d.querySelector(s),
    frame = q("iframe"),
    sheet = q(".bbx-drawing"),
    msg = q("[role=status]");
  const help = q(".bbx-help");
  const reader = help.querySelector("iframe");
  function openArticle(path) {
    reader.src = engine + "/docs/" + path;
  }
  for (const b of help.querySelectorAll("[data-doc]"))
    b.onclick = () => openArticle(b.dataset.doc);
  const partHelp = help.querySelector("select");
  partHelp.onchange = () => {
    if (partHelp.value) openArticle(partHelp.value);
    partHelp.selectedIndex = 0;
  };
  async function loadPartHelp(version) {
    partHelp.disabled = true;
    partHelp.length = 1;
    try {
      const { project } = await request("snapshot");
      if (version !== generation || closing) return;
      const entries = [
        ...project.boards.map((b) => [b.id, "boards/" + b.boardKind]),
        ...project.components.map((p) => [p.id, "parts/" + p.metadataId]),
      ];
      for (const [id, key] of entries) {
        const article = articleIndex[key];
        if (article)
          partHelp.add(new Option(id + " · " + article[1], article[0]));
      }
      partHelp.disabled = partHelp.length < 2;
    } catch {
      /* The manual stays available independently of a running project. */
    }
  }
  let instrument = null, scopeMount = null;
  async function openScope(preferred) {
    if (closing || scopeMount) return;
    const mount = document.createElement("div");
    mount.className = "bbx-oscope";
    scopeMount = mount;
    q(".bbx-viewport").append(mount);
    frame.inert = true;
    function detach() {
      mount.remove();
      scopeMount = null;
      instrument = null;
      if (!closing) {
        frame.inert = false;
        frame.focus();
      }
    }
    try {
      if (!document.querySelector('link[href*="/static/biggy-scope.css"]')) {
        const css = document.createElement("link");
        css.rel = "stylesheet"; css.href = "/static/biggy-scope.css?v=20261207b";
        document.head.append(css);
      }
      const { attachScope } = await import("./biggy-breadboard-scope.js?v=8");
      if (mount.isConnected) instrument = await attachScope(mount, request, preferred, detach);
    } catch (error) {
      detach();
      status("Could not open OScope. " + error.message);
    }
  }
  const waiting = new Map();
  let closing = false,
    legacyClose = null,
    generation = 0,
    requestId = 0;
  function receive(e) {
    if (
      e.source !== frame.contentWindow ||
      e.origin !== engine ||
      e.data?.channel !== channel
    )
      return;
    if (e.data.event === "openScope") { void openScope(e.data.input); return; }
    if (e.data.event === "openHelp") { void setMode("help"); return; }
    const job = waiting.get(e.data.id);
    if (!job) return;
    clearTimeout(job.timer);
    waiting.delete(e.data.id);
    e.data.error ? job.reject(Error(e.data.error)) : job.resolve(e.data.result);
  }
  function request(method, extra = {}, timeout = 2400) {
    return new Promise((resolve, reject) => {
      const id = String(++requestId);
      const timer = setTimeout(() => {
        waiting.delete(id);
        reject(Error("The local simulator is unavailable or still starting."));
      }, timeout);
      waiting.set(id, { resolve, reject, timer });
      frame.contentWindow.postMessage(
        { channel, id, method, handlesScope: true, ...extra },
        engine,
      );
    });
  }
  function status(t) {
    msg.hidden = !t;
    msg.textContent = t;
  }
  let selectedMode = "bench";
  async function setMode(mode) {
    const previous = selectedMode;
    selectedMode = mode;
    const version = ++generation;
    const drawing = mode === "drawing";
    for (const b of d.querySelectorAll("[data-mode]"))
      b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
    frame.inert = mode !== "bench";
    help.hidden = mode !== "help";
    sheet.hidden = !drawing;
    status("");
    if (mode === "help") {
      void loadPartHelp(version);
      if (!reader.hasAttribute("src"))
        openArticle(previous === "drawing" ? "circuit-editor/wiring/" : "");
      return;
    }
    if (drawing) sheet.textContent = "Loading the circuit…";
    const started = performance.now();
    const current = () => version === generation && d.open && !closing;
    while (current()) {
      let snapshot;
      try {
        snapshot = await request("snapshot");
      } catch {
        if (!current()) return;
        const slow = performance.now() - started > 12000;
        if (slow)
          status(
            "Waiting for the local workbench on Smedley. Reconnecting automatically…",
          );
        await new Promise((resolve) => setTimeout(resolve, slow ? 1800 : 200));
        continue;
      }
      if (!current()) return;
      status("");
      if (drawing) {
        try {
          const rendered = document.createElement("div");
          await showSchematic(rendered, snapshot);
          if (current()) sheet.replaceChildren(...rendered.childNodes);
        } catch (error) {
          if (current())
            sheet.textContent = "Could not draw this circuit. " + error.message;
        }
      }
      return;
    }
  }
  for (const b of d.querySelectorAll("[data-mode]"))
    b.onclick = () => setMode(b.dataset.mode);
  const api = Object.freeze({
    snapshot: () => request("snapshot"),
    openProject: (project) =>
      request("openProject", { project: JSON.stringify(project) }),
    compile: () => request("compile"),
    run: () => request("run"),
    stop: () => request("stop"),
  });
  async function close() {
    if (closing) return;
    closing = true;
    instrument?.close(); scopeMount?.remove();
    legacyClose?.();
    try {
      await request("remember", {}, 650);
    } catch {
      /* File export remains available. */
    }
    d.close();
  }
  function openLegacy() {
    if (legacyClose) return;

    openFixture(q("[data-fixture]"));
    legacyClose = window.__biggyBreadboardClose;
    const fixture = document.querySelector("dialog.bb-station[open]");
    fixture?.addEventListener(
      "close",
      () => {
        legacyClose = null;
        if (d.open) {
          window.__biggyBreadboardClose = close;
          window.BiggyBreadboard = legacyApi;
        }
      },
      { once: true },
    );
    window.__biggyBreadboardClose = close;
  }
  q("[data-fixture]").onclick = openLegacy;
  const legacyApi = Object.freeze(
    Object.fromEntries(
      ["project", "inspect", "openProject", "firmware"].map((method) => [
        method,
        (...args) => {
          openLegacy();
          return window.BiggyBreadboard[method](...args);
        },
      ]),
    ),
  );
  window.BiggyBreadboard = legacyApi;
  q("[data-close]").onclick = close;
  d.addEventListener("cancel", (e) => {
    e.preventDefault();
    if (instrument) instrument.close(); else close();
  });
  d.addEventListener(
    "close",
    () => {
      generation++;
      window.removeEventListener("message", receive);
      for (const job of waiting.values()) {
        clearTimeout(job.timer);
        job.reject(Error("Station closed."));
      }
      waiting.clear();
      frame.remove();
      d.remove();
      if (window.__biggyBreadboardClose === close)
        window.__biggyBreadboardClose = null;
      if (window.BiggyBreadboardStation === api) {
        delete window.BiggyBreadboardStation;
        delete window.BiggyBreadboard;
      }
      trigger?.focus();
    },
    { once: true },
  );
  window.addEventListener("message", receive);
  window.BiggyBreadboardStation = api;
  window.__biggyBreadboardClose = close;
  document.body.append(d);
  d.showModal();
  frame.onload = () => setMode(selectedMode);
  frame.src = engine + "/example/hephaestus-analog-threshold";
}
