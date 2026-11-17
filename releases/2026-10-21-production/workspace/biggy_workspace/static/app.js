(() => {
  const HOUR_H = 48;
  const SNAP_MIN = 15;
  // When served under Hermes /biggy-workspace/, script path carries the prefix.
  // Direct PLATO root (/static/app.js) keeps EMBED_ROOT empty.
  const EMBED_ROOT = (() => {
    try {
      const scripts = document.querySelectorAll("script[src]");
      for (let i = scripts.length - 1; i >= 0; i -= 1) {
        const pathname = new URL(scripts[i].getAttribute("src"), location.href).pathname;
        if (!/\/static\/app\.js(?:\?|$)/.test(pathname)) continue;
        const idx = pathname.lastIndexOf("/static/");
        if (idx > 0) return pathname.slice(0, idx);
      }
      const last = scripts[scripts.length - 1];
      if (!last) return "";
      const pathname = new URL(last.getAttribute("src"), location.href).pathname;
      const idx = pathname.lastIndexOf("/static/");
      if (idx > 0) return pathname.slice(0, idx);
      return "";
    } catch (_) {
      return "";
    }
  })();

  // Inside Biggy the host frame already shows the title and Close Workspace; drop the inner banner.
  if (EMBED_ROOT) document.body.classList.add("embedded");

  function apiUrl(path) {
    if (!path || path.charAt(0) !== "/") return path;
    return EMBED_ROOT + path;
  }

  const app = document.getElementById("app");
  const workspaceEntry = document.getElementById("workspace-entry");
  const workspaceEntryMessage = document.getElementById("workspace-entry-message");
  const errorEl = document.getElementById("error");
  const Bootstrap = window.BiggyWorkspaceBootstrap;

  let view = "month";
  let focusDate = isoDate(new Date());
  let planner = null;
  let queryFilter = "";
  let dragState = null;
  let activeFocusId = null;
  let pendingControlPreviewId = null;
  let visionFrame = null; // { id, blob, contentType, capturedAt, source, kind, host, sourceState }
  let visionResult = null; // { text, provenance, capability, frameId }
  let visionTrackEnded = false;
  let visionCapability = null;
  let visionFrameSeq = 0;
  let visionGeneration = 0; // bumped on discard/replace; invalidate in-flight analyze
  let visionPreviewToken = 0;
  const VisionGuard = window.BiggyVisionFrameGuard || {};
  let controlArmed = false;
  let aiBusy = false;
  let lastAiPrompt = "";
  let ragBusy = false;
  let lastRagQuery = "";

  function showError(msg) {
    errorEl.hidden = !msg;
    errorEl.textContent = msg || "";
  }

  /** Map bridge/session error codes to plain language (no Vision-specific claims). */
  function humanizeApiError(raw) {
    const code = String(raw || "").trim();
    const map = {
      bridge_mint_failed: "Workspace session could not be established.",
      bridge_upstream_unreachable: "Workspace host is unreachable.",
      bridge_not_configured: "Workspace bridge is not configured.",
      bridge_redirect_refused: "Workspace session redirect was refused.",
      bridge_mint_invalid: "Workspace session response was invalid.",
      unauthorized: "Workspace session expired or was refused.",
      origin_refused: "Workspace refused this embed origin.",
    };
    if (map[code]) return map[code];
    if (/^bridge_/i.test(code)) return "Workspace session error.";
    return code;
  }

  /** Vision-only: mention preserved image when a current frame is loaded. */
  function withLoadedImageHint(message) {
    const msg = String(message || "").trim();
    if (!msg) return msg;
    if (!visionFrame || !visionFrame.id) return msg;
    if (/image is still loaded/i.test(msg)) return msg;
    return `${msg} Your image is still loaded — you can retry Analyze or Save.`;
  }

  async function apiRaw(path, options = {}) {
    const headers = Object.assign(
      { "Content-Type": "application/json" },
      options.headers || {}
    );
    const res = await fetch(apiUrl(path), Object.assign({ credentials: "same-origin" }, options, { headers }));
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(humanizeApiError(data.error || `HTTP ${res.status}`));
    }
    return data;
  }

  const sharedTaskClient=window.BiggySharedTaskClient.create({raw:apiRaw,url:apiUrl,notify:showError});
  async function api(path,options={}){return sharedTaskClient.request(path,options);}

  async function command(name, params) {
    return api("/api/v1/commands", {
      method: "POST",
      body: JSON.stringify({ command: name, params }),
    });
  }

  function escapeHtml(value) {
    return String(value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function isoDate(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function parseLocal(stamp) {
    // YYYY-MM-DDTHH:MM:SS
    const [datePart, timePart] = stamp.split("T");
    const [y, mo, d] = datePart.split("-").map(Number);
    const [hh, mm, ss] = (timePart || "00:00:00").split(":").map(Number);
    return new Date(y, mo - 1, d, hh || 0, mm || 0, ss || 0);
  }

  function formatStamp(d) {
    return `${isoDate(d)}T${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:00`;
  }

  function minutesOf(stamp) {
    const d = parseLocal(stamp);
    return d.getHours() * 60 + d.getMinutes();
  }

  function snapMinutes(mins) {
    const clamped = Math.max(0, Math.min(24 * 60 - SNAP_MIN, mins));
    return Math.round(clamped / SNAP_MIN) * SNAP_MIN;
  }

  function addMinutes(stamp, delta) {
    const d = parseLocal(stamp);
    d.setMinutes(d.getMinutes() + delta);
    return formatStamp(d);
  }

  function projectColor(projectId) {
    if (!projectId) return "#3d9a7a";
    let hash = 0;
    for (let i = 0; i < projectId.length; i++) {
      hash = (hash * 31 + projectId.charCodeAt(i)) >>> 0;
    }
    const hue = hash % 360;
    return `hsl(${hue} 42% 42%)`;
  }

  function passesFilters(task) {
    const showOpen = document.getElementById("filter-open").checked;
    const showDone = document.getElementById("filter-done").checked;
    const onlyCapture = document.getElementById("filter-capture").checked;
    if (task.status === "archived") return false;
    if (task.status === "done") {
      if (!showDone) return false;
    } else if (!showOpen) {
      return false;
    }
    if (onlyCapture && task.provenance !== "mobile_capture") return false;
    if (queryFilter) {
      const q = queryFilter.toLowerCase();
      if (!String(task.title || "").toLowerCase().includes(q)) return false;
    }
    return true;
  }

  function showApp() {
    workspaceEntry.hidden = true;
    app.hidden = false;
    // Affordance sync first — must not depend on capture-surface / cockpit hooks.
    syncVisionCaptureAffordances();
    // Capture-only embed (VISION → Visual Capture): apply after auth, once hooks installed.
    try {
      installCaptureSurfaceReleaseHooks();
      if (!applyCaptureSurfaceMode()) {
        applyCockpitPanelDeepLink();
      }
    } catch (_) {
      // Deep-link / surface hooks must not block Capture vs Intake affordance honesty.
    }
  }

  /** Honest Capture vs Intake affordances for tablet/browser capability. */
  function syncVisionCaptureAffordances() {
    const captureBtn = document.getElementById("vision-capture");
    const intakeLabel = document.querySelector("label.vision-file-label");
    const fileInput = document.getElementById("vision-file");
    const displayOk = !!(
      navigator.mediaDevices &&
      typeof navigator.mediaDevices.getDisplayMedia === "function"
    );
    if (captureBtn) {
      captureBtn.disabled = !displayOk;
      captureBtn.title = displayOk
        ? "Capture a browser display frame"
        : "Screen capture is unavailable in this browser — use Intake image";
      captureBtn.setAttribute("aria-disabled", displayOk ? "false" : "true");
    }
    if (intakeLabel && fileInput) {
      const intakeOk = !fileInput.disabled;
      intakeLabel.classList.toggle("is-enabled", intakeOk);
      intakeLabel.classList.toggle("is-disabled", !intakeOk);
      intakeLabel.setAttribute("aria-disabled", intakeOk ? "false" : "true");
      intakeLabel.title = intakeOk
        ? "Choose a local image for Visual Capture"
        : "Image intake unavailable";
    }
  }

  /**
   * ARGUS cockpit VISION menu receiving half.
   * After owner auth only (via showApp): open Senses & Control and focus an
   * allowlisted section. Never runs commands, capture, permissions, or guidance.
   * @returns {boolean} true when an allowlisted ?panel= was applied
   */
  function applyCaptureSurfaceMode() {
    const api = window.BiggyCockpitPanel;
    const wanted =
      api && typeof api.resolveCaptureSurface === "function"
        ? api.resolveCaptureSurface(window.location.search)
        : /(?:^|[?&])surface=capture(?:&|$)/.test(window.location.search || "");
    if (!wanted) return false;
    document.body.classList.add("capture-surface");
    document.documentElement.classList.add("capture-surface");
    openSensesDrawer();
    // Keep task selection available; hide unrelated senses panels.
    ["gesture-panel", "guidance-panel", "control-panel"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.hidden = true;
    });
    const vision = document.getElementById("vision-panel");
    if (vision) {
      vision.scrollIntoView({ block: "start", behavior: "auto" });
      if (!vision.hasAttribute("tabindex")) vision.setAttribute("tabindex", "-1");
      try { vision.focus({ preventScroll: true }); } catch (_) {}
    }
    return true;
  }

  let captureSurfaceReleaseHooksInstalled = false;
  function installCaptureSurfaceReleaseHooks() {
    if (captureSurfaceReleaseHooksInstalled) return;
    captureSurfaceReleaseHooksInstalled = true;
    document.documentElement.dataset.captureSurfaceHooks = "1";
    window.addEventListener("message", (event) => {
      if (event.origin !== location.origin) return;
      const data = event.data;
      if (!data || typeof data !== "object") return;
      if (data.type !== "argus-vision-release-capture") return;
      if (typeof discardVision === "function") {
        discardVision().catch(() => {});
      }
    });
    window.addEventListener("pagehide", () => {
      if (typeof discardVision === "function") {
        discardVision().catch(() => {});
      }
    });
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden" && typeof discardVision === "function") {
        discardVision().catch(() => {});
      }
    });
  }

  function applyCockpitPanelDeepLink() {
    const api = window.BiggyCockpitPanel;
    if (!api || typeof api.resolveCockpitPanelParam !== "function") return false;
    const panel = api.resolveCockpitPanelParam(window.location.search);
    if (!panel) return false;
    const sectionId = api.cockpitPanelSectionId(panel);
    if (sectionId === undefined) return false;

    openSensesDrawer();

    if (sectionId === null) {
      const body = document.querySelector("#senses-drawer .drawer-body");
      if (body) body.scrollTop = 0;
      const title = document.getElementById("senses-drawer-title");
      if (title) {
        if (!title.hasAttribute("tabindex")) title.setAttribute("tabindex", "-1");
        title.focus({ preventScroll: true });
      }
      return true;
    }

    const section = document.getElementById(sectionId);
    if (!section) return false;
    section.scrollIntoView({ block: "start", behavior: "auto" });
    if (!section.hasAttribute("tabindex")) section.setAttribute("tabindex", "-1");
    section.focus({ preventScroll: true });
    return true;
  }

  function showWorkspaceEntry(message) {
    workspaceEntryMessage.textContent =
      String(message || "Open Workspace in Biggy to use your existing Biggy session.");
    workspaceEntry.hidden = false;
    app.hidden = true;
  }

  function renderMiniCal() {
    const root = document.getElementById("mini-cal");
    root.innerHTML = "";
    const focus = parseLocal(`${focusDate}T12:00:00`);
    const first = new Date(focus.getFullYear(), focus.getMonth(), 1);
    const startPad = (first.getDay() + 6) % 7; // Monday-first
    const gridStart = new Date(first);
    gridStart.setDate(first.getDate() - startPad);
    const dows = ["M", "T", "W", "T", "F", "S", "S"];
    for (const d of dows) {
      const el = document.createElement("div");
      el.className = "dow";
      el.textContent = d;
      root.appendChild(el);
    }
    const today = isoDate(new Date());
    for (let i = 0; i < 42; i++) {
      const day = new Date(gridStart);
      day.setDate(gridStart.getDate() + i);
      const iso = isoDate(day);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = String(day.getDate());
      if (iso === today) btn.classList.add("today");
      if (iso === focusDate) btn.classList.add("selected");
      if (day.getMonth() !== focus.getMonth()) btn.classList.add("outside");
      btn.addEventListener("click", () => {
        focusDate = iso;
        refresh();
      });
      root.appendChild(btn);
    }
  }

  function renderHeading() {
    const el = document.getElementById("plan-heading");
    if (view === "month" && CalendarLayers) {
      el.textContent = CalendarLayers.monthLabel(focusDate);
    } else if (view === "week") {
      const days = planner && planner.days ? planner.days : [focusDate];
      el.textContent = `Week ${days[0]} → ${days[days.length - 1]}`;
    } else {
      el.textContent = focusDate === isoDate(new Date()) ? `Today · ${focusDate}` : focusDate;
    }
    document.getElementById("view-day").classList.toggle("active", view === "day");
    document.getElementById("view-week").classList.toggle("active", view === "week");
    document.getElementById("view-month").classList.toggle("active", view === "month");
    document.getElementById("task-due").value = "";
  }

  function renderProjects() {
    const list = document.getElementById("project-list");
    const select = document.getElementById("project-select");
    list.innerHTML = "";
    select.innerHTML = '<option value="">No project</option>';
    for (const project of (planner && planner.projects) || []) {
      const li = document.createElement("li");
      li.style.borderLeftColor = projectColor(project.id);
      li.textContent = project.name;
      list.appendChild(li);
      const opt = document.createElement("option");
      opt.value = project.id;
      opt.textContent = project.name;
      select.appendChild(opt);
    }
  }

  function renderInbox() {
    const list = document.getElementById("inbox-list");
    list.innerHTML = "";
    const items = ((planner && planner.unscheduled) || []).filter(passesFilters);
    if (!items.length) {
      list.innerHTML = "<li class='meta'>Inbox empty</li>";
      return;
    }
    for (const task of items) {
      const li = document.createElement("li");
      li.draggable = true;
      li.dataset.taskId = task.id;
      li.tabIndex = 0;
      li.setAttribute("role", "button");
      li.setAttribute("aria-label", "Review Workspace task: " + task.title);
      li.addEventListener("keydown", ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selectContext({kind:"workspace_task", id:task.id}); } });
      li.style.borderLeftColor = projectColor(task.project_id);
      li.innerHTML =
        `<strong>${escapeHtml(task.title)}</strong>` +
        `<span class="meta"> ${escapeHtml(task.priority)}` +
        `${task.due_on ? " · due " + escapeHtml(task.due_on) : ""} · ${escapeHtml(task.status)} · Review task →</span>` +
        `<span class="provenance provenance-${escapeHtml(task.provenance || "unqualified")}">${escapeHtml(task.provenance || "unqualified")}</span>`;
      li.addEventListener("dragstart", (ev) => {
        li.classList.add("dragging");
        ev.dataTransfer.setData("text/biggy-task", JSON.stringify({
          id: task.id,
          revision: task.revision,
          from: "inbox",
        }));
        ev.dataTransfer.effectAllowed = "move";
      });
      li.addEventListener("dragend", () => li.classList.remove("dragging"));
      li.addEventListener("click", () => selectContext({ kind: "workspace_task", id: task.id }));
      list.appendChild(li);
    }
  }

  function renderBrief() {
    const brief = (planner && planner.brief) || {};
    const list = document.getElementById("brief-list");
    list.innerHTML = `
      <li>Open: ${brief.open_count || 0}</li>
      <li>Scheduled: ${brief.scheduled_count || 0}</li>
      <li>Unscheduled: ${brief.unscheduled_count || 0}</li>
      <li>Overdue: ${brief.overdue_count || 0}</li>
      <li>Due in view: ${brief.due_count || 0}</li>
    `;
    const conflicts = document.getElementById("conflict-list");
    conflicts.innerHTML = "";
    const rows = [];
    for (const c of (planner && planner.conflicts) || []) {
      rows.push(`<li>Overlap ${escapeHtml(c.overlap_start)}–${escapeHtml(c.overlap_end)}</li>`);
    }
    let gaps = (planner && planner.gaps) || [];
    // Keep the date explicit even when the selected day is completely busy.
    const gapDay = (planner && planner.gap_date) || (gaps[0] && gaps[0].date) || (planner && planner.days && planner.days[0]) || focusDate;
    if (view === "month") {
      rows.push(`<li class="meta">Free time is shown per day — open Day or Week view.</li>`);
      conflicts.innerHTML = rows.join("");
      return;
    }
    if (gapDay !== focusDate) {
      const label = new Date(`${gapDay}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
      rows.push(`<li class="meta">Free time for ${escapeHtml(label)} (open Day view for another day)</li>`);
    }
    if (EMBED_ROOT && CalendarOverlay && calendarState.loading) {
      rows.push(`<li class="meta">Free time not shown until calendars finish loading.</li>`);
      gaps = [];
    } else if (EMBED_ROOT && CalendarOverlay && calendarState.selected.length) {
      const free = CalendarOverlay.freeGaps(
        gaps, calendarState.selected, calendarState.perSource, calendarState.merged, gapDay
      );
      const names = free.ids.map((id) => (calendarSourceById(id) || {}).summary || id).join(", ");
      if (free.state === "hidden") {
        rows.push(free.reason === "failed"
          ? `<li class="meta">Free time not shown — ${escapeHtml(names)} did not load.</li>`
          : free.reason === "all_day"
            ? `<li class="meta">Free time not shown — all-day event: ${escapeHtml(names)}. Busy status not provided.</li>`
            : `<li class="meta">Free time not shown until calendars finish loading.</li>`);
        gaps = [];
      } else {
        if (free.reason === "busy_all_day") {
          rows.push(`<li class="meta">No free time — busy all day: ${escapeHtml(names)}.</li>`);
        }
        if (free.reason === "clock_change") {
          rows.push(`<li class="meta">Clock changes today; skipped or repeated clock slots are excluded from free time.</li>`);
        }
        gaps = free.gaps;
      }
    }
    for (const g of gaps) {
      const sh = String(Math.floor(g.start_minute / 60)).padStart(2, "0");
      const sm = String(g.start_minute % 60).padStart(2, "0");
      const eh = String(Math.floor(g.end_minute / 60)).padStart(2, "0");
      const em = String(g.end_minute % 60).padStart(2, "0");
      rows.push(`<li>Free ${sh}:${sm}–${eh}:${em} (${g.minutes}m)</li>`);
    }
    conflicts.innerHTML = rows.length ? rows.join("") : "<li class='meta'>No conflicts or open gaps</li>";
  }

  function renderHealth() {
    const health = (planner && planner.health) || {};
    const healthList = document.getElementById("health-list");
    healthList.innerHTML = "";
    const items = [];
    if (health.database) {
      items.push({
        name: "database",
        state: health.database.state,
        last_verified_at: health.database.last_verified_at,
        detail: `schema v${health.database.schema_version}`,
      });
    }
    if (health.worker) items.push(health.worker);
    for (const item of health.integrations || []) items.push(item);
    for (const item of items) {
      const li = document.createElement("li");
      li.className = item.state || "";
      const ts = item.last_verified_at == null ? "no success timestamp" : item.last_verified_at;
      li.textContent = `${item.name}: ${item.state} (${ts}) — ${item.detail || ""}`;
      healthList.appendChild(li);
    }

    const senses = health.senses || {};
    const sensesList = document.getElementById("senses-list");
    sensesList.innerHTML = "";
    for (const key of ["vision", "focus", "gestures", "guidance", "control"]) {
      const entry = senses[key] || senses[key === "gestures" ? "gesture" : key] || {
        state: "unavailable",
        detail: "unknown",
      };
      const li = document.createElement("li");
      li.className = entry.state || "";
      li.textContent = `${key}: ${entry.state} — ${entry.detail || ""}`;
      sensesList.appendChild(li);
    }
    const stopBtn = document.getElementById("emergency-stop");
    stopBtn.hidden = !senses.stop_available;
    controlArmed = !!senses.stop_available;
    if (senses.active_focus_id) activeFocusId = senses.active_focus_id;
    renderFocusStatus(senses);
    renderGuidanceOverlay(senses.guidance_target);
    populateFocusTasks();
    populateControlDevices(senses);
    setGestureEnabled(!!senses.gestures_enabled);
    const guidanceDemo = document.getElementById("guidance-demo");
    if (guidanceDemo) guidanceDemo.disabled = !(visionResult && visionResult.provenance);

    const ai = (health.integrations || []).find((i) => i.name === "local_inference");
    const rag = (health.integrations || []).find((i) => i.name === "rag");
    const argus = (health.integrations || []).find((i) => i.name === "argus");
    const chip = document.getElementById("integration-chip");
    const aiBtn = document.getElementById("ai-command-btn");
    const aiTag = window.BiggyPaPanels
      ? window.BiggyPaPanels.aiRouteTag(ai)
      : { text: "AI route unknown", title: "Route helper did not load." };
    chip.title = aiTag.title;
    chip.dataset.aiRouteModel = aiTag.model || "";
    const ragBtn = document.getElementById("rag-search-btn");
    const ragInput = document.getElementById("rag-input");
    const ragStatus = document.getElementById("rag-status");
    const hermesEmbed = !!EMBED_ROOT;
    const librarySearchReady = hermesEmbed && typeof window.parent.biggyWorkspaceDiscuss === "function";
    if (ragStatus) {
      // Shown only when it tells the owner something; ready/embedded needs no boilerplate.
      let problem = "";
      if (!librarySearchReady) problem = "Open Library in Biggy to use the current conversation.";
      ragStatus.textContent = problem;
      ragStatus.hidden = !problem;
    }
    if (ragBtn && ragInput) {
      ragBtn.disabled = !librarySearchReady || ragBusy;
      ragInput.disabled = !librarySearchReady || ragBusy;
      ragBtn.title = librarySearchReady
        ? "Search the library"
        : "Library search is not available yet";
    }
    if (!ai || ai.state === "unconfigured") {
      const libBit = librarySearchReady ? "Library search on" : "Library search off";
      const argusBit =
        argus && argus.state === "fresh"
          ? "A.R.G.U.S. on"
          : argus && argus.state !== "unconfigured"
            ? "A.R.G.U.S. " + argus.state
            : "A.R.G.U.S. off";
      chip.textContent = `${aiTag.text} · ${libBit} · ${argusBit}`;
      chip.className = "integration-chip warn";
      // Biggy discussion uses the current owner conversation.
      if (aiBtn) {
        aiBtn.disabled = Boolean(ideaUi && ideaUi.topChiefBusy);
        aiBtn.title = "Ask Biggy — current Biggy conversation (same tools as composer)";
      }
    } else if (ai.last_inference_ok === false) {
      chip.textContent = aiTag.text;
      chip.className = "integration-chip bad";
      if (aiBtn) {
        aiBtn.disabled = Boolean(ideaUi && ideaUi.topChiefBusy);
        aiBtn.title = "Ask Biggy — current Biggy conversation (same tools as composer)";
      }
    } else if (ai.inference_verified) {
      chip.textContent = aiTag.text;
      chip.className = "integration-chip";
      if (aiBtn) {
        aiBtn.disabled = Boolean(ideaUi && ideaUi.topChiefBusy);
        aiBtn.title = "Ask Biggy — current Biggy conversation (same tools as composer)";
      }
    } else if (ai.model_listed) {
      // Listing ≠ loaded/working — never claim "ready" from /v1/models alone.
      chip.textContent = aiTag.text;
      chip.className = "integration-chip warn";
      if (aiBtn) {
        aiBtn.disabled = Boolean(ideaUi && ideaUi.topChiefBusy);
        aiBtn.title = "Ask Biggy — current Biggy conversation (same tools as composer)";
      }
    } else if (!ai.available) {
      chip.textContent = aiTag.text;
      chip.className = "integration-chip warn";
      if (aiBtn) {
        aiBtn.disabled = Boolean(ideaUi && ideaUi.topChiefBusy);
        aiBtn.title = "Ask Biggy — current Biggy conversation (same tools as composer)";
      }
    } else {
      chip.textContent = aiTag.text;
      chip.className = "integration-chip warn";
      if (aiBtn) {
        aiBtn.disabled = Boolean(ideaUi && ideaUi.topChiefBusy);
        aiBtn.title = "Ask Biggy — current Biggy conversation (same tools as composer)";
      }
    }

    const activity = document.getElementById("activity-list");
    activity.innerHTML = "";
    const changes = ((planner && planner.activity) || []).slice(0, 10);
    for (const item of changes) {
      const li = document.createElement("li");
      const provenance = item.after && item.after.provenance ? ` · via ${item.after.provenance}` : "";
      li.title = `${item.action} ${item.entity_type} ${item.entity_id} at ${item.at}`;
      li.innerHTML = `${escapeHtml(describeActivity(item))}` +
        `<span class="meta">${escapeHtml(activityWhen(item.at))}${escapeHtml(provenance)}</span>`;
      activity.appendChild(li);
    }
    if (!changes.length) activity.innerHTML = "<li class='meta'>No changes recorded yet.</li>";
  }

  function describeActivity(item) {
    const past = { create: "created", update: "updated", delete: "deleted", archive: "archived",
      complete: "completed", schedule: "scheduled", unschedule: "unscheduled", capture: "captured" };
    const raw = String(item.action || "changed");
    const verb = (past[raw] || raw).replace(/_/g, " ");
    const Verb = verb.charAt(0).toUpperCase() + verb.slice(1);
    const kind = String(item.entity_type || "item").replace(/_/g, " ");
    const src = item.after || item.before || {};
    const name = src.title || src.name || src.label || "";
    return name ? `${Verb} ${kind} “${String(name).slice(0, 80)}”` : `${Verb} ${kind}`;
  }

  function activityWhen(at) {
    const d = new Date(at);
    if (Number.isNaN(d.getTime())) return String(at || "");
    return d.toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }

  function renderFocusStatus(senses) {
    const el = document.getElementById("focus-status");
    if (!el) return;
    const focus = (senses && senses.focus) || {};
    el.textContent = activeFocusId
      ? `${focus.state || "on"} · session ${String(activeFocusId).slice(0, 12)}… — ${focus.detail || ""}`
      : `${focus.state || "off"} — ${focus.detail || "Focus off"}`;
  }

  function renderGuidanceOverlay(target) {
    const overlay = document.getElementById("guidance-overlay");
    const arrow = document.getElementById("guidance-arrow");
    const label = document.getElementById("guidance-label");
    if (!overlay || !arrow || !label) return;
    if (!target || typeof target.x !== "number" || typeof target.y !== "number") {
      overlay.hidden = true;
      return;
    }
    overlay.hidden = false;
    const left = `${Math.max(0, Math.min(1, target.x)) * 100}%`;
    const top = `${Math.max(0, Math.min(1, target.y)) * 100}%`;
    arrow.style.left = left;
    arrow.style.top = top;
    label.style.left = left;
    label.style.top = top;
    label.textContent = target.label || "Look here";
  }

  function populateFocusTasks() {
    const sel = document.getElementById("focus-task");
    if (!sel || !planner) return;
    const current = sel.value;
    const tasks = []
      .concat(planner.timed || [])
      .concat(planner.all_day || [])
      .concat(planner.unscheduled || []);
    const seen = new Set();
    sel.innerHTML = "";
    for (const task of tasks) {
      if (!task || seen.has(task.id) || task.status === "done") continue;
      seen.add(task.id);
      const opt = document.createElement("option");
      opt.value = task.id;
      opt.textContent = task.title;
      sel.appendChild(opt);
    }
    if (current && seen.has(current)) sel.value = current;
    loadEvidenceForTask(sel.value);
  }

  function populateControlDevices(senses) {
    const sel = document.getElementById("control-device");
    if (!sel) return;
    const devices = (senses && senses.devices) || [{ id: "local-poc", label: "Local POC device" }];
    const current = senses && senses.selected_device_id;
    sel.innerHTML = "";
    for (const device of devices) {
      const opt = document.createElement("option");
      opt.value = device.id;
      opt.textContent = device.label || device.id;
      sel.appendChild(opt);
    }
    if (current) sel.value = current;
  }

  function setGestureEnabled(enabled) {
    const box = document.getElementById("gestures-enable");
    if (box) box.checked = !!enabled;
    for (const btn of document.querySelectorAll("[data-gesture]")) {
      btn.disabled = !enabled;
    }
  }

  function openSensesDrawer() {
    document.getElementById("senses-drawer").hidden = false;
    refreshControlAudit();
  }

  function closeSensesDrawer() {
    document.getElementById("senses-drawer").hidden = true;
  }

  async function refreshControlAudit() {
    const list = document.getElementById("control-audit-list");
    if (!list) return;
    try {
      const data = await api("/api/v1/control/audit");
      list.innerHTML = "";
      for (const row of data.audit || []) {
        const li = document.createElement("li");
        li.textContent = `${row.at} · ${row.action}/${row.command} → ${row.result}` +
          (row.detail ? ` — ${row.detail}` : "");
        list.appendChild(li);
      }
      if (!list.children.length) {
        const li = document.createElement("li");
        li.textContent = "No control audit records yet.";
        list.appendChild(li);
      }
    } catch (err) {
      list.innerHTML = `<li>${escapeHtml(err.message || String(err))}</li>`;
    }
  }

  /** Gesture adapter: same planner actions as pointer/keyboard/touch. */
  async function applyGestureAction(action) {
    const mapped = await command("gesture", { action });
    if (action === "nav_prev") {
      stepFocus(-1);
      await refresh();
    } else if (action === "nav_next") {
      stepFocus(1);
      await refresh();
    } else if (action === "nav_today") {
      focusDate = isoDate(new Date());
      await refresh();
    } else if (action === "view_day") {
      view = "day";
      await refresh();
    } else if (action === "view_week") {
      view = "week";
      await refresh();
    } else if (action === "stop") {
      pendingControlPreviewId = null;
      document.getElementById("control-run").disabled = true;
      await refresh();
      await refreshControlAudit();
    } else if (action === "select") {
      // Selection remains pointer/keyboard primary; gesture only acknowledges.
    }
    return mapped;
  }

  async function emergencyStop(reason) {
    try {
      await command("control_stop", { reason: reason || "owner_stop" });
      pendingControlPreviewId = null;
      document.getElementById("control-run").disabled = true;
      await refresh();
      await refreshControlAudit();
      showError("");
    } catch (err) {
      showError(err.message || String(err));
    }
  }

  function armPhysicalCancel() {
    const cancel = (ev) => {
      if (!controlArmed) return;
      const target = ev.target;
      if (target && target.closest && target.closest("#senses-drawer, #emergency-stop, #open-senses-drawer")) {
        return;
      }
      emergencyStop("physical_input");
    };
    window.addEventListener("pointerdown", cancel, true);
    window.addEventListener("keydown", cancel, true);
  }

  function canvasToBlob(canvas, type, quality) {
    return new Promise((resolve) => canvas.toBlob(resolve, type || "image/png", quality));
  }

  async function blobToBase64(blob) {
    const buf = await blob.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let binary = "";
    for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
    return btoa(binary);
  }

  function setVisionViewerError(msg) {
    const el = document.getElementById("vision-viewer-error");
    if (!el) return;
    el.hidden = !msg;
    el.textContent = msg || "";
  }

  function setVisionSourceState(state, detail) {
    const el = document.getElementById("vision-source-state");
    if (!el) return;
    if (!state || state === "ok") {
      el.hidden = true;
      el.textContent = "";
      return;
    }
    el.hidden = false;
    el.textContent = `Source ${state}${detail ? ` — ${detail}` : ""}. Guidance cannot click or type.`;
  }

  function setVisionButtons({ analyze, save, attach, discard }) {
    const a = document.getElementById("vision-analyze");
    const s = document.getElementById("vision-save");
    const t = document.getElementById("vision-attach");
    const d = document.getElementById("vision-discard");
    if (a) a.disabled = !analyze;
    if (s) s.disabled = !save;
    if (t) t.disabled = !attach;
    if (d) d.disabled = !discard;
  }

  async function refreshVisionCapability() {
    const el = document.getElementById("vision-capability");
    if (!el) return;
    try {
      const data = await api("/api/v1/vision/capability");
      visionCapability = data.capability || null;
      const c = visionCapability || {};
      const orig = c.original_max_bytes || VisionGuard.VISION_ORIGINAL_MAX_BYTES || 1500000;
      const infer = c.inference_max_bytes || VisionGuard.VISION_INFERENCE_MAX_BYTES || 400000;
      const summary =
        (typeof c.owner_summary === "string" && c.owner_summary.trim())
          ? c.owner_summary.trim()
          : (typeof c.detail === "string" && c.detail.trim() ? c.detail.trim() : "Local analysis status unknown");
      // Owner-facing only — keep model/route diagnostics out of the visible line.
      el.textContent =
        `${summary}` +
        ` · intake ≤${orig} B · inference ≤${infer} B`;
    } catch (err) {
      el.textContent = "Local vision capability unavailable to read.";
    }
  }

  /** Build a JPEG under inference max for analyze; preserve original blob for save. */
  async function buildInferenceImage(blob, contentType) {
    const maxInfer = VisionGuard.VISION_INFERENCE_MAX_BYTES || 400000;
    if (blob.size <= maxInfer) {
      return { blob, contentType: contentType || "image/png" };
    }
    const url = URL.createObjectURL(blob);
    try {
      const img = await new Promise((resolve, reject) => {
        const i = new Image();
        i.onload = () => resolve(i);
        i.onerror = () => reject(new Error("Could not decode image for inference resize"));
        i.src = url;
      });
      let w = img.naturalWidth || 1280;
      let h = img.naturalHeight || 720;
      const canvas = document.createElement("canvas");
      let quality = 0.85;
      let out = null;
      for (let attempt = 0; attempt < 8; attempt++) {
        canvas.width = Math.max(64, Math.round(w));
        canvas.height = Math.max(64, Math.round(h));
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        out = await canvasToBlob(canvas, "image/jpeg", quality);
        if (out && out.size <= maxInfer) break;
        w *= 0.75;
        h *= 0.75;
        quality = Math.max(0.45, quality - 0.08);
      }
      if (!out || out.size > maxInfer) {
        throw new Error(
          `Could not resize inference image under ${maxInfer} bytes; try a smaller intake.`
        );
      }
      return { blob: out, contentType: "image/jpeg" };
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  function applyVisionPreview(blob, meta) {
    visionGeneration += 1;
    visionResult = null;
    visionTrackEnded = false;
    setVisionViewerError("");
    const next = VisionGuard.nextFrameId
      ? VisionGuard.nextFrameId(visionFrameSeq)
      : { seq: visionFrameSeq + 1, id: "vf_" + (visionFrameSeq + 1) };
    visionFrameSeq = next.seq;
    visionFrame = {
      id: next.id,
      blob,
      contentType: meta.contentType || "image/png",
      capturedAt: meta.capturedAt,
      source: meta.source || "screen_share",
      kind: meta.kind || "screen_capture",
      host: meta.host || "smedley",
      sourceState: meta.sourceState || "ok",
    };
    const frameId = visionFrame.id;
    const loadToken = ++visionPreviewToken;
    const canvas = document.getElementById("vision-preview");
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      const still =
        VisionGuard.isPreviewLoadCurrent
          ? VisionGuard.isPreviewLoadCurrent(
              loadToken,
              visionPreviewToken,
              visionFrame && visionFrame.id,
              frameId
            )
          : loadToken === visionPreviewToken && visionFrame && visionFrame.id === frameId;
      if (!still) {
        URL.revokeObjectURL(url);
        return;
      }
      const w = img.naturalWidth || 1280;
      const h = img.naturalHeight || 720;
      canvas.width = Math.min(960, w);
      canvas.height = Math.round((canvas.width / w) * h) || 180;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      canvas.hidden = false;
    };
    img.onerror = () => URL.revokeObjectURL(url);
    img.src = url;
    document.getElementById("vision-text").hidden = true;
    document.getElementById("vision-text").textContent = "";
    setVisionButtons({ analyze: true, save: true, attach: false, discard: true });
    const wire = VisionGuard.estimateBase64WireBytes
      ? VisionGuard.estimateBase64WireBytes(blob.size)
      : Math.ceil(blob.size / 3) * 4;
    document.getElementById("vision-meta").textContent =
      `Source: ${visionFrame.source} · host ${visionFrame.host} · ${visionFrame.capturedAt}` +
      ` · ${blob.size} B raw (~${wire} B base64) · not retained until save`;
    setVisionSourceState(visionFrame.sourceState);
  }

  async function captureScreenFrame() {
    // Permission is requested only here, after the owner clicks Capture.
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
      showError("Screen capture is unavailable in this browser.");
      return;
    }
    let stream = null;
    try {
      stream = await navigator.mediaDevices.getDisplayMedia({
        video: true,
        audio: false,
      });
      const track = stream.getVideoTracks()[0];
      const settings = track.getSettings ? track.getSettings() : {};
      track.addEventListener("ended", () => {
        visionTrackEnded = true;
        if (visionFrame) visionFrame.sourceState = "lost";
        setVisionSourceState("lost", "share ended or window closed");
      });
      const video = document.createElement("video");
      video.srcObject = stream;
      video.muted = true;
      await video.play();
      const canvas = document.getElementById("vision-preview");
      const w = video.videoWidth || 1280;
      const h = video.videoHeight || 720;
      canvas.width = Math.min(960, w);
      canvas.height = Math.round((canvas.width / w) * h);
      const ctx = canvas.getContext("2d");
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      track.stop();
      stream.getTracks().forEach((t) => t.stop());
      stream = null;
      const blob = await canvasToBlob(canvas);
      const capturedAt = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
      const source = settings.displaySurface || settings.label || "screen_share";
      applyVisionPreview(blob, {
        contentType: "image/png",
        capturedAt,
        source,
        kind: "screen_capture",
        host: "smedley",
        sourceState: visionTrackEnded ? "lost" : "ok",
      });
      await command("capture_preview_ack", { source, captured_at: capturedAt });
      await refresh();
      showError("");
    } catch (err) {
      if (stream) stream.getTracks().forEach((t) => t.stop());
      const msg = err && err.name === "NotAllowedError"
        ? "Capture canceled by owner."
        : (err.message || String(err));
      if (err && err.name === "NotAllowedError") {
        setVisionSourceState("canceled", "permission denied or picker dismissed");
      }
      showError(withLoadedImageHint(msg));
    }
  }

  async function intakeVisionFile(file) {
    if (!file) return;
    const type = file.type || "image/png";
    const reject =
      VisionGuard.intakeRejectReason
        ? VisionGuard.intakeRejectReason(file.size, type)
        : null;
    if (reject) {
      showError(reject);
      return;
    }
    if (["image/png", "image/jpeg", "image/webp"].indexOf(type) < 0) {
      showError("Unsupported image type.");
      return;
    }
    const maxOrig = VisionGuard.VISION_ORIGINAL_MAX_BYTES || 1500000;
    if (file.size > maxOrig) {
      showError(`Image exceeds ${maxOrig} byte intake limit.`);
      return;
    }
    const capturedAt = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
    // Paint first: tablet intake must succeed independently of Workspace mint/session.
    applyVisionPreview(file, {
      contentType: type,
      capturedAt,
      source: file.name || "image_intake",
      kind: "image_intake",
      host: "smedley",
      sourceState: "ok",
    });
    let sessionNote = "";
    try {
      await command("capture_preview_ack", {
        source: visionFrame.source,
        captured_at: capturedAt,
      });
    } catch (err) {
      sessionNote = err.message || String(err);
    }
    try {
      await refresh();
    } catch (err) {
      if (!sessionNote) sessionNote = err.message || String(err);
    }
    showError(sessionNote ? withLoadedImageHint(sessionNote) : "");
  }

  async function discardVision() {
    visionGeneration += 1;
    visionPreviewToken += 1;
    visionFrame = null;
    visionResult = null;
    visionTrackEnded = false;
    setVisionViewerError("");
    const canvas = document.getElementById("vision-preview");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    canvas.hidden = true;
    document.getElementById("vision-text").hidden = true;
    document.getElementById("vision-text").textContent = "";
    setVisionButtons({ analyze: false, save: false, attach: false, discard: false });
    document.getElementById("vision-meta").textContent = "Capture discarded — nothing retained";
    setVisionSourceState(null);
    const guide = document.getElementById("guidance-demo");
    if (guide) guide.disabled = true;
    await command("vision_discard", {});
    await refresh();
  }

  async function analyzeVision() {
    if (!visionFrame) {
      showError("Capture or intake a frame first.");
      return;
    }
    if (visionFrame.sourceState && visionFrame.sourceState !== "ok") {
      showError(`Source is ${visionFrame.sourceState}; capture a fresh frame before analyze.`);
      return;
    }
    const snapshot = {
      id: visionFrame.id,
      gen: visionGeneration,
      capturedAt: visionFrame.capturedAt,
    };
    try {
      const original_b64 = await blobToBase64(visionFrame.blob);
      if (
        !VisionGuard.isAnalyzeResultCurrent ||
        !VisionGuard.isAnalyzeResultCurrent(snapshot, visionFrame, visionGeneration)
      ) {
        return;
      }
      const infer = await buildInferenceImage(visionFrame.blob, visionFrame.contentType);
      if (
        !VisionGuard.isAnalyzeResultCurrent(snapshot, visionFrame, visionGeneration)
      ) {
        return;
      }
      const body = {
        content_type: visionFrame.contentType,
        image_base64: original_b64,
        prompt:
          "Describe useful on-screen context for guidance; return brief text only. Do not click or type.",
        source: visionFrame.source,
        captured_at: visionFrame.capturedAt,
        host: visionFrame.host,
      };
      if (infer.blob.size !== visionFrame.blob.size || infer.contentType !== visionFrame.contentType) {
        body.inference_image_base64 = await blobToBase64(infer.blob);
        body.inference_content_type = infer.contentType;
      }
      if (
        !VisionGuard.isAnalyzeResultCurrent(snapshot, visionFrame, visionGeneration)
      ) {
        return;
      }
      const result = await api("/api/v1/vision/analyze", {
        method: "POST",
        body: JSON.stringify(body),
      });
      if (
        !VisionGuard.isAnalyzeResultCurrent(snapshot, visionFrame, visionGeneration)
      ) {
        return;
      }
      if (result.capability) {
        visionCapability = result.capability;
        const capEl = document.getElementById("vision-capability");
        if (capEl) {
          const c = result.capability || {};
          const summary =
            (typeof c.owner_summary === "string" && c.owner_summary.trim())
              ? c.owner_summary.trim()
              : (typeof c.detail === "string" && c.detail.trim()
                ? c.detail.trim()
                : "Local analysis status unknown");
          capEl.textContent = summary;
        }
      }
      if (!result.available) {
        visionResult = {
          text: null,
          provenance: null,
          failure: result.message || "Unavailable",
          capability: result.capability,
          frameId: snapshot.id,
        };
        setVisionButtons({ analyze: true, save: true, attach: false, discard: true });
        document.getElementById("guidance-demo").disabled = true;
        document.getElementById("vision-text").hidden = false;
        document.getElementById("vision-text").textContent = result.message || "Unavailable";
        showError(result.message || "Local vision unavailable");
      } else {
        visionResult = {
          text: result.text,
          provenance: result.provenance,
          failure: null,
          capability: result.capability,
          frameId: snapshot.id,
        };
        document.getElementById("vision-text").hidden = false;
        document.getElementById("vision-text").textContent = result.text;
        setVisionButtons({ analyze: true, save: true, attach: true, discard: true });
        document.getElementById("guidance-demo").disabled = false;
        showError("");
      }
      try {
        await refresh();
      } catch (refreshErr) {
        // Analysis already succeeded locally; do not drop the frame or text.
        showError(withLoadedImageHint(refreshErr.message || String(refreshErr)));
      }
    } catch (err) {
      if (
        VisionGuard.isAnalyzeResultCurrent &&
        VisionGuard.isAnalyzeResultCurrent(snapshot, visionFrame, visionGeneration)
      ) {
        showError(withLoadedImageHint(err.message || String(err)));
      }
    }
  }

  async function saveVisionEvidence() {
    if (!visionFrame) {
      showError("Capture or intake a frame first.");
      return;
    }
    const taskId = document.getElementById("focus-task").value;
    if (!taskId) {
      showError("Select an existing task to save task media (no new task is created).");
      return;
    }
    if (visionResult && visionResult.frameId && visionResult.frameId !== visionFrame.id) {
      showError("Analysis belongs to a previous frame; re-analyze this capture before save.");
      return;
    }
    const snapshot = {
      id: visionFrame.id,
      gen: visionGeneration,
      capturedAt: visionFrame.capturedAt,
    };
    try {
      const image_base64 = await blobToBase64(visionFrame.blob);
      if (
        !VisionGuard.isAnalyzeResultCurrent(snapshot, visionFrame, visionGeneration)
      ) {
        showError("Capture changed before save completed.");
        return;
      }
      const params = {
        task_id: taskId,
        kind: visionFrame.kind,
        content_type: visionFrame.contentType,
        image_base64,
        source: visionFrame.source,
        host: visionFrame.host,
        captured_at: visionFrame.capturedAt,
        source_state: visionFrame.sourceState || "ok",
      };
      if (visionResult && visionResult.text && visionResult.provenance) {
        params.analysis_text = visionResult.text;
        params.analysis_provenance = visionResult.provenance;
      } else if (visionResult && visionResult.failure) {
        params.analysis_failure = visionResult.failure;
      }
      const out = await command("vision_evidence_save", params);
      if (
        !VisionGuard.isAnalyzeResultCurrent(snapshot, visionFrame, visionGeneration)
      ) {
        // Save may have succeeded; still clear local preview safely.
      }
      await discardVision();
      await loadEvidenceForTask(taskId);
      showError("");
      if (out && out.artifact) {
        document.getElementById("vision-meta").textContent =
          `Saved ${out.artifact.id} · sha256 ${out.artifact.sha256.slice(0, 12)}…`;
      }
    } catch (err) {
      showError(withLoadedImageHint(err.message || String(err)));
    }
  }

  async function attachVision() {
    if (!visionResult || !visionResult.text) {
      showError("Analyze a capture before attaching text-only notes.");
      return;
    }
    if (visionFrame && visionResult.frameId && visionResult.frameId !== visionFrame.id) {
      showError("Analysis belongs to a previous frame; re-analyze before attach.");
      return;
    }
    const taskId = document.getElementById("focus-task").value;
    if (!taskId) {
      showError("Select a task to attach task media.");
      return;
    }
    try {
      await command("vision_attach", {
        task_id: taskId,
        text: visionResult.text,
        provenance: visionResult.provenance,
      });
      await discardVision();
      showError("");
    } catch (err) {
      showError(withLoadedImageHint(err.message || String(err)));
    }
  }

  function openEvidenceOriginal(url, title) {
    const href = apiUrl(url);
    setVisionViewerError("");
    try {
      if (parent !== window && parent.BiggyDocumentViewer) {
        if (parent.BiggyDocumentViewer.open(href, title || "Task media")) return;
      }
    } catch (_) { /* cross-origin parent */ }
    if (window.BiggyDocumentViewer && window.BiggyDocumentViewer.open(href, title || "Task media")) {
      return;
    }
    setVisionViewerError(
      "Shared document viewer is unavailable. Original was not opened in a new tab; " +
        "reload Hermes/Workspace so BiggyDocumentViewer is present, then reopen."
    );
    showError("Document viewer unavailable — task media stays in-app only.");
  }

  let visionEvidenceLoadToken = 0;

  async function loadEvidenceForTask(taskId) {
    const wrap = document.getElementById("vision-evidence-list");
    const list = document.getElementById("vision-evidence-items");
    if (!wrap || !list) return;
    const token = ++visionEvidenceLoadToken;
    if (!taskId) {
      wrap.hidden = true;
      list.innerHTML = "";
      return;
    }
    try {
      const data = await api(`/api/v1/evidence?task_id=${encodeURIComponent(taskId)}`);
      if (token !== visionEvidenceLoadToken) return;
      const rows = data.artifacts || [];
      list.innerHTML = "";
      wrap.hidden = rows.length === 0;
      for (const art of rows) {
        if (token !== visionEvidenceLoadToken) return;
        const li = document.createElement("li");
        const meta = document.createElement("span");
        meta.textContent =
          `${art.kind} · ${art.source} · ${art.captured_at} · ${art.source_state} · ${art.sha256.slice(0, 12)}… `;
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.textContent = "Reopen original";
        openBtn.addEventListener("click", () => openEvidenceOriginal(art.original_url, art.source));
        li.appendChild(meta);
        li.appendChild(openBtn);
        const analysisUrl =
          art.analysis_url || `/api/v1/evidence/${encodeURIComponent(art.id)}/analysis.txt`;
        let hasAnalysis = false;
        try {
          const detail = await api(`/api/v1/evidence/${encodeURIComponent(art.id)}`);
          if (token !== visionEvidenceLoadToken) return;
          const analyses = (detail && detail.analyses) || [];
          hasAnalysis = analyses.some(
            (row) => row && row.available && typeof row.text === "string" && row.text.trim()
          );
        } catch (_) {
          hasAnalysis = false;
        }
        if (hasAnalysis) {
          const analysisBtn = document.createElement("button");
          analysisBtn.type = "button";
          analysisBtn.textContent = "Reopen analysis";
          analysisBtn.addEventListener("click", () =>
            openEvidenceOriginal(analysisUrl, `${art.source || "task media"} analysis`)
          );
          li.appendChild(document.createTextNode(" "));
          li.appendChild(analysisBtn);
        }
        if (token !== visionEvidenceLoadToken) return;
        list.appendChild(li);
      }
    } catch (_) {
      if (token === visionEvidenceLoadToken) wrap.hidden = true;
    }
  }

  function buildTimelineSkeleton(days) {
    const timeline = document.getElementById("timeline");
    timeline.innerHTML = "";
    timeline.classList.toggle("week", view === "week" && !window.matchMedia("(max-width: 719px)").matches);
    const labels = document.createElement("div");
    labels.className = "hour-labels";
    for (let h = 0; h < 24; h++) {
      const lab = document.createElement("div");
      lab.className = "hour-label";
      lab.textContent = `${String(h).padStart(2, "0")}:00`;
      labels.appendChild(lab);
    }
    timeline.appendChild(labels);

    const narrow = window.matchMedia("(max-width: 719px)").matches;
    const renderDays = view === "week" && narrow ? [focusDate] : days;
    const today = isoDate(new Date());
    buildDayHeaders(renderDays, today, timeline.classList.contains("week"));

    for (const day of renderDays) {
      const col = document.createElement("div");
      col.className = "day-col";
      col.dataset.date = day;
      if (day === focusDate) col.classList.add("focus-day");
      if (day === today) col.classList.add("today");
      col.addEventListener("dragover", (ev) => {
        ev.preventDefault();
        col.classList.add("drop-target");
      });
      col.addEventListener("dragleave", () => col.classList.remove("drop-target"));
      col.addEventListener("drop", async (ev) => {
        ev.preventDefault();
        col.classList.remove("drop-target");
        const raw = ev.dataTransfer.getData("text/biggy-task");
        if (!raw) return;
        let payload;
        try { payload = JSON.parse(raw); } catch { return; }
        const rect = col.getBoundingClientRect();
        const y = ev.clientY - rect.top;
        const startMin = snapMinutes((y / HOUR_H) * 60);
        const start = `${day}T${String(Math.floor(startMin / 60)).padStart(2, "0")}:${String(startMin % 60).padStart(2, "0")}:00`;
        let duration = 60;
        if (payload.from === "timed" && payload.start && payload.end) {
          duration = Math.max(SNAP_MIN, minutesOf(payload.end) - minutesOf(payload.start));
        }
        const end = addMinutes(start, duration);
        await applyScheduleWithRollback(payload, start, end, false);
      });
      timeline.appendChild(col);
    }
    return timeline;
  }

  function timeZoneLabel() {
    try {
      const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
      const part = new Intl.DateTimeFormat(undefined, { timeZoneName: "short" })
        .formatToParts(new Date()).find((p) => p.type === "timeZoneName");
      return { short: (part && part.value) || zone || "local", zone: zone || "browser local time" };
    } catch (_) {
      return { short: "local", zone: "browser local time" };
    }
  }

  function buildDayHeaders(renderDays, today, week) {
    const scroll = document.getElementById("timeline-scroll");
    let head = document.getElementById("day-headers");
    if (!head) {
      head = document.createElement("div");
      head.id = "day-headers";
      head.className = "day-headers";
      scroll.insertBefore(head, scroll.firstChild);
    }
    head.classList.toggle("week", week);
    head.innerHTML = "";
    const tz = timeZoneLabel();
    const corner = document.createElement("div");
    corner.className = "day-head-tz";
    corner.textContent = tz.short;
    corner.title = `Times shown in ${tz.zone}`;
    head.appendChild(corner);
    for (const day of renderDays) {
      const d = new Date(`${day}T12:00:00`);
      const cell = document.createElement("div");
      cell.className = "day-head" + (day === today ? " today" : "") + (day === focusDate ? " focus-day" : "");
      cell.dataset.date = day;
      const weekday = d.toLocaleDateString(undefined, { weekday: "short" });
      const date = d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
      cell.innerHTML = `<span class="dow">${escapeHtml(weekday)}</span> <span class="dom">${escapeHtml(date)}</span>` +
        (day === today ? ` <span class="today-tag">Today</span>` : "");
      cell.setAttribute("aria-label", `${d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })}${day === today ? ", today" : ""}`);
      head.appendChild(cell);
    }
  }

  function placeNowLine(col, day) {
    if (day !== isoDate(new Date())) return;
    const now = new Date();
    const mins = now.getHours() * 60 + now.getMinutes();
    const line = document.createElement("div");
    line.className = "now-line";
    line.style.top = `${(mins / 60) * HOUR_H}px`;
    col.appendChild(line);
  }

  function renderCanvas() {
    const scroll = document.getElementById("timeline-scroll");
    const savedScroll = scroll && !scroll.hidden && scroll.dataset.scrolled
      ? scroll.scrollTop : 7 * HOUR_H;
    const days = (planner && planner.days) || [focusDate];
    const monthMode = view === "month" && !!CalendarLayers;
    document.getElementById("month-grid").hidden = !monthMode;
    document.getElementById("timeline-scroll").hidden = monthMode;
    document.getElementById("all-day-row").hidden = monthMode;
    if (monthMode) {
      renderMonthGrid(days);
      return;
    }
    buildTimelineSkeleton(days);
    const allDay = document.getElementById("all-day-blocks");
    allDay.innerHTML = "";
    let timedCount = 0;

    for (const task of (planner && planner.all_day) || []) {
      if (!passesFilters(task)) continue;
      allDay.appendChild(makeBlock(task, { allDay: true }));
      timedCount += 1;
    }

    for (const task of (planner && planner.timed) || []) {
      if (!passesFilters(task)) continue;
      const start = task.scheduled_start;
      if (!start) continue;
      const day = start.slice(0, 10);
      const col = document.querySelector(`.day-col[data-date="${day}"]`);
      if (!col) continue;
      const block = makeBlock(task, { allDay: false });
      const startMin = minutesOf(task.scheduled_start);
      const endMin = minutesOf(task.scheduled_end);
      block.style.top = `${(startMin / 60) * HOUR_H}px`;
      block.style.height = `${Math.max(18, ((endMin - startMin) / 60) * HOUR_H)}px`;
      col.appendChild(block);
      timedCount += 1;
    }

    for (const day of days) {
      const col = document.querySelector(`.day-col[data-date="${day}"]`);
      if (col) placeNowLine(col, day);
    }

    document.getElementById("canvas-empty").hidden = timedCount > 0;
    drawCalendarLayer();

    // Keep morning hours above the fold on desktop.
    // Rebuilding the timeline can clamp scrollTop to zero while it is empty.
    // Restore the previous position after rebuilding, including async source refreshes.
    if (scroll && scroll.clientHeight > 0) {
      scroll.scrollTop = savedScroll;
      scroll.dataset.scrolled = "1";
    }
  }

  function makeBlock(task, { allDay }) {
    const el = document.createElement("div");
    el.className = "block" + (task.status === "done" ? " done" : "");
    el.dataset.taskId = task.id;
    el.dataset.revision = String(task.revision);
    el.dataset.start = task.scheduled_start || "";
    el.dataset.end = task.scheduled_end || "";
    el.style.setProperty("--block-color", projectColor(task.project_id));
    const when = allDay
      ? "all day"
      : `${(task.scheduled_start || "").slice(11, 16)}–${(task.scheduled_end || "").slice(11, 16)}`;
    el.innerHTML =
      `<button type="button" class="complete-btn" title="Toggle complete">${task.status === "done" ? "✓" : "○"}</button>` +
      `<div class="title">${escapeHtml(task.title)}</div>` +
      `<div class="when">${escapeHtml(when)}</div>` +
      (task.provenance === "mobile_capture"
        ? `<span class="provenance provenance-mobile_capture">Phone capture</span>`
        : "") +
      (allDay ? "" : `<div class="resize-handle" data-resize="1"></div>`);
    if (selectedContext && selectedContext.kind === "workspace_task" && selectedContext.id === task.id) {
      el.classList.add("selected");
    }
    el.addEventListener("click", (ev) => {
      if (ev.target && ev.target.closest && ev.target.closest(".complete-btn, .resize-handle")) return;
      selectContext({ kind: "workspace_task", id: task.id });
    });

    el.querySelector(".complete-btn").addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const next = task.status === "done" ? "reopen_task" : "complete_task";
      try {
        await command(next, { task_id: task.id, revision: task.revision });
        await refresh();
        showError("");
      } catch (err) {
        showError(err.message || String(err));
      }
    });

    if (!allDay) {
      el.draggable = true;
      el.addEventListener("dragstart", (ev) => {
        if (ev.target && ev.target.dataset && ev.target.dataset.resize) {
          ev.preventDefault();
          return;
        }
        el.classList.add("dragging");
        dragState = {
          id: task.id,
          revision: task.revision,
          start: task.scheduled_start,
          end: task.scheduled_end,
        };
        ev.dataTransfer.setData("text/biggy-task", JSON.stringify({
          id: task.id,
          revision: task.revision,
          from: "timed",
          start: task.scheduled_start,
          end: task.scheduled_end,
        }));
      });
      el.addEventListener("dragend", () => {
        el.classList.remove("dragging");
        dragState = null;
      });

      const handle = el.querySelector(".resize-handle");
      if (handle) {
        handle.addEventListener("pointerdown", (ev) => beginResize(ev, el, task));
      }
    }
    return el;
  }

  async function applyScheduleWithRollback(payload, start, end, allDay) {
    const snapshot = {
      id: payload.id,
      revision: payload.revision,
      start: payload.start || null,
      end: payload.end || null,
    };
    // Optimistic UI: move block immediately if present.
    const block = document.querySelector(`.block[data-task-id="${payload.id}"]`);
    const prevTop = block ? block.style.top : null;
    const prevHeight = block ? block.style.height : null;
    if (block && start && end) {
      const startMin = minutesOf(start);
      const endMin = minutesOf(end);
      block.style.top = `${(startMin / 60) * HOUR_H}px`;
      block.style.height = `${Math.max(18, ((endMin - startMin) / 60) * HOUR_H)}px`;
    }
    try {
      await command(payload.from === "inbox" ? "schedule_task" : "move_task", {
        task_id: payload.id,
        revision: payload.revision,
        scheduled_start: start,
        scheduled_end: end,
        all_day: !!allDay,
      });
      await refresh();
      showError("");
    } catch (err) {
      if (block && prevTop != null) {
        block.style.top = prevTop;
        block.style.height = prevHeight;
      }
      showError(`Schedule write failed — rolled back. ${err.message || err}`);
      await refresh();
    }
    return snapshot;
  }

  function beginResize(ev, el, task) {
    ev.preventDefault();
    ev.stopPropagation();
    const startY = ev.clientY;
    const originEnd = task.scheduled_end;
    const originStart = task.scheduled_start;
    const originHeight = el.getBoundingClientRect().height;
    const prev = { top: el.style.top, height: el.style.height, end: originEnd, revision: task.revision };
    const onMove = (mv) => {
      const dy = mv.clientY - startY;
      const deltaMin = snapMinutes(Math.round((dy / HOUR_H) * 60));
      const nextEnd = addMinutes(originStart, minutesOf(originEnd) - minutesOf(originStart) + deltaMin);
      if (nextEnd <= originStart) return;
      const endMin = minutesOf(nextEnd);
      const startMin = minutesOf(originStart);
      el.style.height = `${Math.max(18, ((endMin - startMin) / 60) * HOUR_H)}px`;
      el.dataset.pendingEnd = nextEnd;
    };
    const onUp = async () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      const pendingEnd = el.dataset.pendingEnd || originEnd;
      delete el.dataset.pendingEnd;
      if (pendingEnd === originEnd) return;
      try {
        await command("resize_task", {
          task_id: task.id,
          revision: task.revision,
          scheduled_start: originStart,
          scheduled_end: pendingEnd,
        });
        await refresh();
        showError("");
      } catch (err) {
        el.style.top = prev.top;
        el.style.height = prev.height;
        showError(`Resize failed — rolled back. ${err.message || err}`);
        await refresh();
      }
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  let plannerRequestGeneration = 0;
  async function refresh() {
    const generation = ++plannerRequestGeneration;
    const requestedDate = focusDate;
    const requestedView = view;
    let next;
    try {
      next = await api(`/api/v1/planner?date=${encodeURIComponent(requestedDate)}&view=${encodeURIComponent(requestedView)}`);
    } catch (err) {
      if (generation !== plannerRequestGeneration || requestedDate !== focusDate || requestedView !== view) return;
      throw err;
    }
    if (generation !== plannerRequestGeneration || requestedDate !== focusDate || requestedView !== view) return;
    planner = next;
    renderHeading();
    renderMiniCal();
    renderProjects();
    renderInbox();
    renderBrief();
    renderCanvas();
    renderHealth();
    renderTaskSources();
    renderSelectedCard();
    ensureTodaySources();
  }

  /** Model the ai_assist action resolves, as reported by /api/v1/ai (same route config). */
  function aiRouteModel() {
    const ai = ((planner && planner.health && planner.health.integrations) || [])
      .find((i) => i.name === "local_inference");
    return ai && ai.state !== "unconfigured" && ai.model ? String(ai.model) : null;
  }

  let lastAiProbeAt = 0;

  async function probeAiHealthOnce() {
    lastAiProbeAt = Date.now();
    // Explicit readiness probe — not attached to every planner date/nav refresh.
    try {
      const aiProbe = await api("/api/v1/ai");
      if (planner && planner.health && Array.isArray(planner.health.integrations) && aiProbe && aiProbe.ai) {
        const integrations = planner.health.integrations.slice();
        const idx = integrations.findIndex((i) => i.name === "local_inference");
        if (idx >= 0) integrations[idx] = aiProbe.ai;
        else integrations.push(aiProbe.ai);
        planner.health.integrations = integrations;
        renderHealth();
      }
    } catch (_) {
      // Keep planner-cached AI status if probe fails.
    }
  }

  async function probeHermesIntegrationsOnce() {
    // Same-origin Hermes routes exist only when Workspace is under /biggy-workspace/.
    if (!EMBED_ROOT || !planner || !planner.health) return;
    const integrations = Array.isArray(planner.health.integrations)
      ? planner.health.integrations.slice()
      : [];
    const stamp = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
    try {
      const ragResp = await fetch("/api/biggy/rag/health", {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      if (ragResp.ok) {
        const body = await ragResp.json().catch(() => ({}));
        const ok =
          body &&
          (body.status === "ok" ||
            body.api_alive === true ||
            String(body.status || "").toLowerCase() === "healthy");
        const row = {
          name: "rag",
          state: ok ? "unknown" : "unavailable",
          last_verified_at: null,
          detail: ok
            ? "Library index service responded on this machine; source/index freshness not verified."
            : "Library index service did not report healthy.",
          endpoint_kind: "hermes_embed",
        };
        const idx = integrations.findIndex((i) => i.name === "rag");
        if (idx >= 0) integrations[idx] = row;
        else integrations.push(row);
      }
    } catch (_) {
      /* keep planner row */
    }
    try {
      const argusResp = await fetch("/api/biggy/v6/health", {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      if (argusResp.ok) {
        const body = await argusResp.json().catch(() => ({}));
        const online = !!(body && body.online === true && body.state === "online");
        const row = {
          name: "argus",
          state: online ? "fresh" : "unavailable",
          last_verified_at: online ? stamp : null,
          detail: online
            ? body.model
              ? `A.R.G.U.S. online · ${body.model}`
              : "A.R.G.U.S. online."
            : (body && body.error) || "A.R.G.U.S. is not online.",
          observation: "hermes_embed",
        };
        const idx = integrations.findIndex((i) => i.name === "argus");
        if (idx >= 0) integrations[idx] = row;
        else integrations.push(row);
      }
    } catch (_) {
      /* keep planner row */
    }
    planner.health.integrations = integrations;
    renderHealth();
  }

  // —— Today: calendar overlays, task sources, readiness, selected item ——
  // Everything below reads existing Biggy routes (same origin when embedded).
  // No provider writes, no Office Planner writes, no background polling.
  const CalendarOverlay = window.BiggyCalendarOverlay || null;
  const CalendarLayers = window.BiggyCalendarLayers || null;
  const TodaySources = window.BiggyTodaySources || null;
  const IdeaHandoff = window.BiggyIdeaHandoff || null;
  const calendarState = {
    sources: [],
    overlayNote: "",
    selected: [],
    perSource: {},
    merged: [],
    rangeKey: "",
    connection: null,
    loading: false,
    revision: 0,
    fetchedAt: 0,
  };
  const todayState = {
    started: false,
    weather: { state: "idle", message: "Not checked yet." },
    mail: { state: "idle", message: "Not checked — use Check mail." },
    phone: { state: "idle", message: "Not checked — use Check phone." },
    office: { state: "idle", message: "", items: [], counts: null },
    officeRangeKey: "",
  };
  let selectedContext = null;

  function clockNow(ms) {
    const d = new Date(ms || Date.now());
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
  }

  /** GET a same-origin Biggy route (not under EMBED_ROOT). Never throws; reports status/body/error. */
  async function biggyGet(biggyPath, timeoutMs) {
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs || 20000) : null;
    try {
      const res = await fetch(biggyPath, {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
        signal: ctrl ? ctrl.signal : undefined,
      });
      const body = await res.json().catch(() => null);
      return { status: res.status, body, error: null };
    } catch (err) {
      const aborted = err && err.name === "AbortError";
      return { status: 0, body: null, error: aborted ? "timed out" : (err && err.message) || String(err) };
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function calendarSourceById(id) {
    return calendarState.sources.find((s) => String(s.id) === String(id)) || null;
  }

  function visibleDays() {
    return (planner && planner.days) || [focusDate];
  }

  function ensureTodaySources() {
    if (!EMBED_ROOT) {
      for (const id of ["calendar-refresh", "check-mail", "open-mail", "check-phone", "reconnect-phone", "open-phone", "open-hal-glass", "hal-dash-refresh"]) {
        const btn = document.getElementById(id);
        if (btn) btn.title = "Available when Workspace is opened inside Biggy (uses your Biggy session).";
      }
      renderCalendarRail();
      renderLayerRail();
      renderReadiness();
      return;
    }
    if (!todayState.started) {
      todayState.started = true;
      for (const id of ["calendar-refresh", "check-mail", "open-mail", "check-phone", "reconnect-phone", "open-phone", "open-hal-glass", "hal-dash-refresh"]) {
        const btn = document.getElementById(id);
        if (btn) btn.disabled = false;
      }
      refreshWeather();
      refreshHalDashboards();
    }
    const range = CalendarOverlay && CalendarOverlay.rangeForDays(visibleDays());
    const key = range ? `${range.start}|${range.end}` : "";
    if (key && key !== calendarState.rangeKey) refreshCalendars();
    if (key && key !== todayState.officeRangeKey) refreshOfficePlanner(key);
    if (layerState.on && layerRangeKey() !== layerState.rangeKey) refreshFootballLayer(false);
    else renderLayerRail();
  }

  async function refreshCalendars() {
    if (!EMBED_ROOT || !CalendarOverlay) return;
    const range = CalendarOverlay.rangeForDays(visibleDays());
    if (!range) return;
    const rev = ++calendarState.revision;
    calendarState.rangeKey = `${range.start}|${range.end}`;
    calendarState.loading = true;
    renderCalendarRail();
    renderCalendarNote();
    renderReadiness();
    renderBrief();
    const url = (id) =>
      `/api/biggy/pa/calendar?start=${encodeURIComponent(range.start)}` +
      `&end=${encodeURIComponent(range.end)}&calendar_id=${encodeURIComponent(id)}`;
    // Primary request also returns Biggy's calendar list (ids, names, colours).
    const first = await biggyGet(url("primary"));
    if (rev !== calendarState.revision) return;
    const body = first.body || {};
    calendarState.connection = CalendarOverlay.classifySource(first.status, first.body, first.error);
    if (Array.isArray(body.calendar_sources) && body.calendar_sources.length) {
      calendarState.sources = body.calendar_sources.filter((s) => s && s.id);
    } else if (!calendarState.sources.length) {
      calendarState.sources = [{ id: "primary", summary: "Primary calendar", primary: true, background_color: "#34d399" }];
    }
    calendarState.overlayNote = String(body.overlay_error || "");
    calendarState.selected = CalendarOverlay.resolveSelection(
      CalendarOverlay.readSelection(window.localStorage),
      calendarState.sources
    );
    const perSource = {};
    const record = (id, res) => {
      const cls = CalendarOverlay.classifySource(res.status, res.body, res.error);
      const source = calendarSourceById(id);
      // Partial verified rows remain visible, while the error state withholds free time.
      const events = res.status === 200 && res.body?.connected === true && !res.body?.reconnect_required
        ? CalendarOverlay.eventsInRange(
          ((res.body && res.body.events) || []).map((row) => CalendarOverlay.normalizeEvent(row, source)).filter(Boolean),
          range
        )
        : [];
      if (cls.state === "ready") cls.message = CalendarOverlay.countLabel(events.length);
      else if (events.length) cls.message += ` · ${events.length} partial event${events.length === 1 ? "" : "s"} shown`;
      perSource[id] = Object.assign({}, cls, { events, fetchedAt: Date.now() });
    };
    if (calendarState.selected.includes("primary")) record("primary", first);
    const others = calendarState.selected.filter((id) => id !== "primary");
    for (const id of others) perSource[id] = { state: "loading", message: "Loading…", events: [] };
    calendarState.perSource = perSource;
    renderCalendarRail();
    renderBrief();
    await Promise.all(others.map(async (id) => record(id, await biggyGet(url(id)))));
    if (rev !== calendarState.revision) return;
    calendarState.perSource = perSource;
    calendarState.merged = CalendarOverlay.mergeEvents(
      calendarState.selected.map((id) => (perSource[id] && perSource[id].events) || []),
      calendarState.selected
    );
    calendarState.loading = false;
    calendarState.fetchedAt = Date.now();
    if (selectedContext && selectedContext.kind === "calendar_event" &&
        !calendarState.merged.some((ev) => ev.key === selectedContext.key)) {
      selectedContext = null;
    }
    renderCalendarRail();
    renderCanvas();
    renderReadiness();
    renderSelectedCard();
    renderBrief();
  }

  function calendarProblems() {
    const out = [];
    for (const id of calendarState.selected) {
      const s = calendarState.perSource[id];
      if (!s || s.state === "ready" || s.state === "loading") continue;
      const src = calendarSourceById(id);
      out.push(`${(src && src.summary) || id}: ${s.message}`);
    }
    if (!calendarState.selected.includes("primary") && calendarState.connection &&
        calendarState.connection.state !== "ready") {
      out.push(calendarState.connection.message);
    }
    return out;
  }

  function renderCalendarRail() {
    const status = document.getElementById("calendar-status");
    const list = document.getElementById("calendar-source-list");
    if (!status || !list) return;
    list.innerHTML = "";
    if (!EMBED_ROOT) {
      status.textContent = "Calendar overlays are available when Workspace is opened inside Biggy.";
      return;
    }
    if (!CalendarOverlay) {
      status.textContent = "Calendar overlay module did not load.";
      return;
    }
    if (calendarState.loading && !calendarState.sources.length) {
      status.textContent = "Loading calendars from Biggy…";
      return;
    }
    const fresh = CalendarOverlay.freshness(calendarState.fetchedAt, Date.now());
    const eventCount = calendarState.merged.length;
    status.textContent = calendarState.loading
      ? "Refreshing calendars…"
      : calendarState.fetchedAt
        ? `${eventCount} event${eventCount === 1 ? "" : "s"} in view · fetched ${clockNow(calendarState.fetchedAt)}` +
          (fresh === "stale" ? " · stale, refresh" : "") +
          " · Biggy may cache up to 30 s"
        : "Not loaded yet.";
    for (const source of calendarState.sources) {
      const id = String(source.id);
      const li = document.createElement("li");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.id = `cal-src-${id.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 60)}`;
      box.checked = calendarState.selected.includes(id);
      box.addEventListener("change", () => toggleCalendarSource(id, box.checked));
      const swatch = document.createElement("span");
      swatch.className = "cal-swatch";
      swatch.style.setProperty("--swatch", source.background_color || "#34d399");
      const label = document.createElement("label");
      label.htmlFor = box.id;
      label.textContent = String(source.summary || id);
      const stateEl = document.createElement("span");
      const s = calendarState.perSource[id];
      if (box.checked && s) {
        stateEl.className = `cal-source-state state-${s.state}`;
        stateEl.textContent = s.state === "ready" ? s.message : `${s.state.replace("_", " ")} — ${s.message}`;
      } else {
        stateEl.className = "cal-source-state";
        stateEl.textContent = `${source.primary ? "primary · " : ""}${source.access_role || "reader"}${box.checked ? "" : " · hidden"}`;
      }
      label.appendChild(stateEl);
      li.append(box, swatch, label);
      list.appendChild(li);
    }
    if (calendarState.overlayNote) {
      const li = document.createElement("li");
      li.className = "meta";
      li.textContent = `Additional calendars unavailable: ${calendarState.overlayNote}`;
      list.appendChild(li);
    }
  }

  function toggleCalendarSource(id, on) {
    const next = calendarState.selected.filter((x) => x !== id);
    if (on) next.push(id);
    const ordered = calendarState.sources.map((s) => String(s.id)).filter((x) => next.includes(x));
    calendarState.selected = ordered;
    if (!CalendarOverlay.writeSelection(window.localStorage, ordered)) {
      showError("Calendar choice could not be saved in this browser; it applies until reload.");
    }
    calendarState.rangeKey = "";
    refreshCalendars();
  }

  function makeCalendarBlock(ev, className) {
    const el = document.createElement("div");
    el.className = className;
    el.setAttribute("role", "button");
    el.tabIndex = 0;
    el.style.setProperty("--cal-color", ev.color);
    const ctx = ev.layerGame ? { kind: "layer_game", id: ev.layerGame.id } : { kind: "calendar_event", key: ev.key };
    if (selectedContext && selectedContext.kind === ctx.kind &&
        (ctx.kind === "layer_game" ? selectedContext.id === ctx.id : selectedContext.key === ctx.key)) {
      el.classList.add("selected");
    }
    if (ev.layerGame) el.classList.add("layer-event");
    const sources = [ev.calendarSummary].concat(ev.alsoOn.map((a) => a.calendarSummary));
    el.title = `${ev.summary} — ${sources.join(" + ")}`;
    const select = () => selectContext(ctx);
    el.addEventListener("click", select);
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        select();
      }
    });
    return el;
  }

  function renderCalendarNote() {
    const note = document.getElementById("calendar-canvas-note");
    const problems = EMBED_ROOT && CalendarOverlay ? calendarProblems() : [];
    if (note) {
      let kind = "";
      let text = "";
      if (problems.length) {
        kind = "note-error";
        text = `Calendar not fully loaded — ${problems.join(" · ")}. Missing events are not shown as free time.`;
      } else if (EMBED_ROOT && CalendarOverlay && calendarState.loading) {
        kind = "note-loading";
        text = "Loading calendar events from Biggy…";
      } else if (EMBED_ROOT && CalendarOverlay && calendarState.fetchedAt && !calendarState.merged.length) {
        const n = calendarState.selected.length;
        kind = "note-empty";
        text = n
          ? `No calendar events in view — ${n} calendar${n === 1 ? "" : "s"} checked.`
          : "No calendars selected — choose calendars in the Calendars panel.";
      }
      note.hidden = !text;
      note.className = `calendar-canvas-note ${kind}`.trim();
      note.textContent = text;
    }
  }

  function drawCalendarLayer() {
    renderCalendarNote();
    const shown = displayEvents();
    if (!CalendarOverlay || !shown.length) return;
    const cols = Array.from(document.querySelectorAll(".day-col"));
    const days = cols.map((c) => c.dataset.date);
    const layout = CalendarOverlay.layoutForDays(shown, days);
    const allDayRoot = document.getElementById("all-day-blocks");
    const placedAllDay = new Set();
    const weekday = (d) => d.toLocaleDateString(undefined, { weekday: "short" });
    const daySpan = (ev) => {
      const last = new Date(ev.end.getTime() - 1);
      const first = weekday(ev.start);
      return first === weekday(last) && ev.end - ev.start <= 86400000 ? first : `${first}–${weekday(last)}`;
    };
    let drawn = 0;
    for (const day of days) {
      for (const ev of layout[day].allDay) {
        if (placedAllDay.has(ev.key)) continue;
        placedAllDay.add(ev.key);
        const chip = makeCalendarBlock(ev, "cal-chip");
        chip.textContent = days.length > 1 ? `${ev.summary} · ${daySpan(ev)}` : ev.summary;
        allDayRoot.appendChild(chip);
        drawn += 1;
      }
    }
    for (const col of cols) {
      const items = layout[col.dataset.date].timed;
      if (!items.length) continue;
      col.classList.add("has-cal");
      for (const item of items) {
        const ev = item.event;
        const el = makeCalendarBlock(ev, "cal-block");
        const width = 50 / item.lanes;
        el.style.left = `calc(${50 + width * item.lane}% + 1px)`;
        el.style.width = `calc(${width}% - 3px)`;
        el.style.top = `${(item.startMin / 60) * HOUR_H}px`;
        el.style.height = `${Math.max(ev.layerGame ? 44 : 18, ((item.endMin - item.startMin) / 60) * HOUR_H)}px`;
        const title = document.createElement("div");
        title.className = "title";
        title.textContent = ev.summary;
        const when = document.createElement("div");
        when.className = "when";
        const hhmm = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
        when.textContent = ev.layerGame
          ? `Kickoff ${hhmm(item.startMin)}`
          : `${item.continuesBefore ? "… " : ""}${hhmm(item.startMin)}–${item.endMin >= 1440 ? "24:00" : hhmm(item.endMin)}${item.continuesAfter ? " …" : ""}`;
        const src = document.createElement("div");
        src.className = "src";
        src.textContent = ev.alsoOn.length ? `${ev.calendarSummary} +${ev.alsoOn.length}` : ev.calendarSummary;
        el.append(title, when, src);
        col.appendChild(el);
        drawn += 1;
      }
    }
    if (drawn) document.getElementById("canvas-empty").hidden = true;
  }

  // —— Auburn Football layer and Month grid ——
  // Games live in the Workspace layer store, fed from Biggy's read-only pass-through of HAL's
  // existing football feed. Nothing is written to Google or HAL; owner notes are Workspace annotations.
  const layerState = {
    on: CalendarLayers ? CalendarLayers.readLayerOn(window.localStorage) : false,
    spec: null,
    games: [],
    state: "idle",
    message: "Not loaded yet.",
    feed: null,
    synced: false,
    loadedAt: 0,
    rangeKey: "",
    rev: 0,
  };

  function displayEvents() {
    const base = calendarState.merged || [];
    if (!CalendarLayers || !layerState.on || !layerState.games.length) return base;
    const games = layerState.games.map((g) => CalendarLayers.gameEvent(g, layerState.spec)).filter(Boolean);
    return base.concat(games).sort((a, b) => a.start - b.start);
  }

  function layerRangeKey() {
    const days = visibleDays();
    return `${days[0]}|${days[days.length - 1]}`;
  }

  async function refreshFootballLayer(forceSync) {
    if (!EMBED_ROOT || !CalendarLayers) return;
    const rev = ++layerState.rev;
    const days = visibleDays();
    layerState.rangeKey = layerRangeKey();
    layerState.state = "loading";
    layerState.message = "Loading Auburn Football…";
    renderLayerRail();
    if (forceSync || !layerState.synced) {
      const res = await biggyGet(CalendarLayers.BIGGY_FOOTBALL, 15000);
      if (rev !== layerState.rev) return;
      layerState.feed = CalendarLayers.classifyFeed(res.status, res.body, res.error);
      if (res.body && res.body.schema === "biggy.pa.football.v1") {
        try {
          const out = await api(CalendarLayers.layerPath("/sync"), { method: "POST", body: JSON.stringify({ feed: res.body }) });
          layerState.feed = CalendarLayers.classifySync(layerState.feed, out);
          layerState.synced = layerState.feed.state === "ready";
        } catch (err) {
          layerState.feed = { state: "error", message: `Workspace layer sync failed: ${err.message || err}` };
        }
      }
    }
    try {
      const [layers, games] = await Promise.all([
        api("/api/v1/calendar-layers"),
        api(CalendarLayers.layerPath("/games")),
      ]);
      if (rev !== layerState.rev) return;
      layerState.spec = (layers.layers || []).find((l) => l.id === CalendarLayers.LAYER_ID) || null;
      layerState.games = games.games || [];
      const sync = (layerState.spec && layerState.spec.sync) || null;
      const stored = layerState.spec ? layerState.spec.game_count : 0;
      const counts = `${CalendarLayers.gamesForDays(layerState.games, days).length} in view · ${stored} stored`;
      const scope = sync && !sync.schedule_provided ? " · HAL lists the next game only" : "";
      const feed = layerState.feed || { state: "ready", message: "" };
      layerState.state = feed.state === "ready" ? "ready" : feed.state;
      layerState.message = feed.state === "ready"
        ? `${counts}${sync && sync.source_updated ? ` · HAL updated ${sync.source_updated}` : ""}${scope}${feed.note ? ` · ${feed.note}` : ""}`
        : `${feed.message} · ${counts}`;
    } catch (err) {
      if (rev !== layerState.rev) return;
      layerState.state = "error";
      layerState.message = `Workspace layer unavailable: ${err.message || err}`;
      layerState.games = [];
    }
    layerState.loadedAt = Date.now();
    renderLayerRail();
    renderCanvas();
    renderSelectedCard();
  }

  function renderLayerRail() {
    const list = document.getElementById("calendar-layer-list");
    if (!list) return;
    list.innerHTML = "";
    if (!CalendarLayers) return;
    const li = document.createElement("li");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.id = "layer-auburn-football";
    box.checked = layerState.on;
    box.disabled = !EMBED_ROOT;
    box.addEventListener("change", () => toggleFootballLayer(box.checked));
    const swatch = document.createElement("span");
    swatch.className = "cal-swatch";
    swatch.style.setProperty("--swatch", (layerState.spec && layerState.spec.color) || "#f26522");
    const label = document.createElement("label");
    label.htmlFor = box.id;
    label.textContent = "Auburn Football 2026";
    const stateEl = document.createElement("span");
    stateEl.className = `cal-source-state state-${layerState.state}`;
    stateEl.textContent = !EMBED_ROOT
      ? "Available inside Biggy (HAL football feed)"
      : !layerState.on ? "hidden" : layerState.message;
    label.appendChild(stateEl);
    li.append(box, swatch, label);
    list.appendChild(li);
  }

  function toggleFootballLayer(on) {
    layerState.on = !!on;
    if (!CalendarLayers.writeLayerOn(window.localStorage, layerState.on)) {
      showError("Layer choice could not be saved in this browser; it applies until reload.");
    }
    if (layerState.on && !layerState.loadedAt) refreshFootballLayer(false);
    renderLayerRail();
    renderCanvas();
    renderSelectedCard();
  }

  function renderMonthGrid(days) {
    const root = document.getElementById("month-grid");
    root.innerHTML = "";
    renderCalendarNote();
    document.getElementById("canvas-empty").hidden = true;
    const today = isoDate(new Date());
    const narrow = window.matchMedia("(max-width: 719px)").matches;
    const perCell = narrow ? 2 : 3;
    for (const iso of days.slice(0, 7)) {
      const head = document.createElement("div");
      head.className = "month-dow";
      head.setAttribute("role", "columnheader");
      head.textContent = new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { weekday: narrow ? "narrow" : "short" });
      root.appendChild(head);
    }
    const layout = CalendarOverlay ? CalendarOverlay.layoutForDays(displayEvents(), days) : {};
    const tasksByDay = {};
    const addTask = (day, task, timeLabel) => {
      (tasksByDay[day] = tasksByDay[day] || []).push({ task, timeLabel });
    };
    for (const t of (planner && planner.all_day) || []) {
      if (passesFilters(t)) addTask(String(t.scheduled_start || t.due_on || "").slice(0, 10), t, "");
    }
    for (const t of (planner && planner.timed) || []) {
      if (passesFilters(t) && t.scheduled_start) addTask(t.scheduled_start.slice(0, 10), t, t.scheduled_start.slice(11, 16));
    }
    const clock = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    for (const cell of CalendarLayers.monthCells(days, focusDate, today)) {
      const box = document.createElement("div");
      box.className = "month-cell" + (cell.inMonth ? "" : " outside") + (cell.today ? " today" : "") + (cell.focus ? " focus-day" : "");
      box.setAttribute("role", "gridcell");
      box.dataset.date = cell.iso;
      const dayBtn = document.createElement("button");
      dayBtn.type = "button";
      dayBtn.className = "month-day";
      dayBtn.textContent = String(cell.dom);
      dayBtn.setAttribute("aria-label", `Open ${new Date(`${cell.iso}T12:00:00`).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })} in Day view`);
      dayBtn.addEventListener("click", () => openDayFromMonth(cell.iso));
      box.appendChild(dayBtn);
      const entry = layout[cell.iso] || { allDay: [], timed: [] };
      const items = [];
      for (const ev of entry.allDay) items.push({ ev, label: ev.summary });
      for (const it of entry.timed) {
        if (it.continuesBefore) continue;
        items.push({ ev: it.event, label: `${clock(it.event.start)} ${it.event.summary}` });
      }
      for (const { task, timeLabel } of tasksByDay[cell.iso] || []) items.push({ task, label: `${timeLabel ? timeLabel + " " : ""}${task.title}` });
      for (const item of items.slice(0, perCell)) {
        let el;
        if (item.ev) {
          el = makeCalendarBlock(item.ev, "month-item cal-item");
        } else {
          el = document.createElement("div");
          el.className = "month-item task-item";
          el.setAttribute("role", "button");
          el.tabIndex = 0;
          el.style.setProperty("--cal-color", projectColor(item.task.project_id));
          const pick = () => selectContext({ kind: "workspace_task", id: item.task.id });
          el.addEventListener("click", pick);
          el.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              pick();
            }
          });
          if (selectedContext && selectedContext.kind === "workspace_task" && selectedContext.id === item.task.id) el.classList.add("selected");
        }
        el.textContent = item.label;
        box.appendChild(el);
      }
      if (items.length > perCell) {
        const more = document.createElement("button");
        more.type = "button";
        more.className = "month-more";
        more.textContent = `+${items.length - perCell} more`;
        more.addEventListener("click", () => openDayFromMonth(cell.iso));
        box.appendChild(more);
      }
      root.appendChild(box);
    }
  }

  async function openDayFromMonth(iso) {
    focusDate = iso;
    view = "day";
    await refresh();
  }

  function renderGameDetail(root, title, game) {
    const L = CalendarLayers;
    title.textContent = L.matchup(game);
    root.appendChild(title);
    root.appendChild(detailList([
      ["Opponent", game.opponent],
      ["Date", new Date(`${game.date}T12:00:00`).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" })],
      ["Kickoff", L.kickoffText(game)],
      ["Venue", L.venueText(game)],
      ["Broadcast", L.broadcastText(game)],
      ["Schedule status", L.statusText(game)],
      ["Layer", "Auburn Football 2026 (Workspace layer, not Google)"],
      ["Source", `HAL football feed · updated ${game.source.updated || "unknown"} · ${game.source.role === "next" ? "listed as next game" : "schedule"}`],
      ["Changes", game.history.length ? `${game.history.length} source change${game.history.length === 1 ? "" : "s"} recorded (revision ${game.revision})` : ""],
    ]));
    const addLinks = (heading, rows, note) => {
      const safe = (rows || []).filter((n) => L.safeLink(n.link));
      if (!safe.length) return;
      const h = document.createElement("p");
      h.className = "sel-subhead";
      h.textContent = heading;
      const ul = document.createElement("ul");
      ul.className = "game-news";
      for (const n of safe.slice(0, 8)) {
        const li = document.createElement("li");
        const a = document.createElement("a");
        a.href = L.safeLink(n.link);
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = n.title;
        li.appendChild(a);
        if (n.source) li.appendChild(document.createTextNode(` · ${n.source}`));
        ul.appendChild(li);
      }
      const p = document.createElement("p");
      p.className = "meta";
      p.textContent = note;
      root.append(h, ul, p);
    };
    addLinks("Game news", game.news, "Matched by opponent name in HAL's news feed; dates are when HAL carried the story, not publication time.");
    if (!game.news.length) {
      const p = document.createElement("p");
      p.className = "meta";
      p.textContent = "No game-specific news in HAL's feed yet.";
      root.appendChild(p);
    }
    const sync = layerState.spec && layerState.spec.sync;
    const upcoming = game.source.role === "next";
    if (upcoming && sync) addLinks("Other recent Auburn news", sync.general_news, "Not matched to this game.");
    const noteLabel = document.createElement("label");
    noteLabel.className = "sel-subhead";
    noteLabel.htmlFor = "game-owner-note";
    noteLabel.textContent = "Owner note (kept across refreshes)";
    const noteBox = document.createElement("textarea");
    noteBox.id = "game-owner-note";
    noteBox.rows = 2;
    noteBox.maxLength = 2000;
    const current = game.annotations && game.annotations["owner.note"];
    noteBox.value = current && typeof current.value === "string" ? current.value : "";
    const save = document.createElement("button");
    save.type = "button";
    save.className = "secondary small";
    save.textContent = "Save note";
    const status = document.createElement("span");
    status.className = "meta";
    status.textContent = current ? ` Saved ${current.updated_at}` : "";
    save.addEventListener("click", async () => {
      save.disabled = true;
      const text = noteBox.value.trim();
      try {
        const body = text ? { set: { "owner.note": text } } : { remove: ["owner.note"] };
        const out = await api(L.layerPath(`/games/${encodeURIComponent(game.id)}/annotations`), { method: "PATCH", body: JSON.stringify(body) });
        const idx = layerState.games.findIndex((g) => g.id === game.id);
        if (idx >= 0 && out.game) layerState.games[idx] = out.game;
        renderSelectedCard();
      } catch (err) {
        status.textContent = ` Not saved: ${err.message || err}`;
        save.disabled = false;
      }
    });
    const row = document.createElement("div");
    row.className = "row";
    row.append(save, status);
    root.append(noteLabel, noteBox, row);
    const others = Object.keys(game.annotations || {}).filter((k) => k !== "owner.note");
    if (others.length) {
      root.appendChild(detailList(others.map((k) => [k, JSON.stringify(game.annotations[k].value).slice(0, 200)])));
    }
    const ids = document.createElement("p");
    ids.className = "sel-ids";
    ids.textContent = `game ${game.id}${game.source.event_id ? ` · source event ${game.source.event_id}` : ""}`;
    root.appendChild(ids);
  }

  async function refreshOfficePlanner(key) {
    if (!EMBED_ROOT || !TodaySources) return;
    const generation = (todayState.officeRefreshGeneration || 0) + 1;
    todayState.officeRefreshGeneration = generation;
    todayState.officeRangeKey = key || todayState.officeRangeKey;
    todayState.office = Object.assign({}, todayState.office, { state: "loading", message: "Loading Office Planner…" });
    renderTaskSources();
    const res = await biggyGet("/api/biggy/pa/planner");
    if (generation !== todayState.officeRefreshGeneration) return;
    if (res.error || res.status !== 200) {
      todayState.office = {
        state: "error",
        message: `Office Planner unavailable (${res.error || `HTTP ${res.status}`}).`,
        items: [],
        counts: null,
      };
    } else {
      todayState.office = TodaySources.summarizeOfficePlanner(res.body, visibleDays(), isoDate(new Date()));
    }
    todayState.office.checkedAt = Date.now();
    renderTaskSources();
    renderSelectedCard();
  }

  function renderTaskSources() {
    const ws = document.getElementById("workspace-task-source");
    const status = document.getElementById("office-planner-status");
    const list = document.getElementById("office-planner-list");
    if (!ws || !status || !list) return;
    const brief = (planner && planner.brief) || {};
    ws.textContent =
      `Workspace — edited here: ${brief.open_count || 0} active (open or waiting) · ${brief.scheduled_count || 0} scheduled · ` +
      `${brief.unscheduled_count || 0} unscheduled.`;
    list.innerHTML = "";
    if (!EMBED_ROOT) {
      status.textContent = "Office Planner tasks are listed when Workspace is opened inside Biggy.";
      return;
    }
    const office = todayState.office;
    const when = TodaySources && office.checkedAt
      ? ` · ${TodaySources.collectionCheckedLabel(office.checkedAt)}`
      : office.checkedAt ? ` · collected ${clockNow(office.checkedAt)}` : "";
    status.textContent = office.state === "ready"
      ? `Office Planner — read-only here, edit in Biggy: ${office.message}${when}`
      : office.state === "idle" ? "Office Planner not loaded yet." : `Office Planner — ${office.message}`;
    for (const item of (office.items || []).slice(0, 8)) {
      const li = document.createElement("li");
      if (item.overdue) li.classList.add("overdue");
      if (selectedContext && selectedContext.kind === "office_task" && selectedContext.id === item.id) {
        li.classList.add("selected");
      }
      li.textContent = `${item.title} · ${item.overdue ? "overdue " : "due "}${item.due}${item.status === "waiting" ? " · waiting" : ""}`;
      li.addEventListener("click", () => selectContext({ kind: "office_task", id: item.id }));
      const review = document.createElement("button");
      review.type = "button";
      review.className = "secondary small";
      review.textContent = "Review source task";
      review.setAttribute("aria-label", "Review Office Planner task: " + item.title);
      review.addEventListener("click", event => { event.stopPropagation(); openOfficeTaskReview(item, review); });
      li.appendChild(review);
      list.appendChild(li);
    }
  }

  function openOfficeTaskReview(item, trigger) {
    const matches = (todayState.office.items || []).filter(row => row.id === item?.id);
    const fresh = matches.length === 1 ? matches[0] : null;
    if (!EMBED_ROOT || !fresh || !/^[A-Za-z0-9_-]{1,128}$/.test(fresh.id)
        || !Number.isSafeInteger(fresh.version) || fresh.version < 1 || fresh.version !== item.version) {
      showError("This source task changed or its review route is unavailable. Refresh Task Sources before reviewing it.");
      return false;
    }
    let hostDocument;
    let reviewSessionId;
    try {
      if (window.parent === window || window.parent.location.origin !== location.origin) throw new Error("unavailable");
      const scope = window.parent.biggyWorkspaceTaskReviewContext?.();
      if (scope?.profile !== 'biggy' || typeof scope.session_id !== 'string' || !scope.session_id
          || scope.session_id !== parentBiggyConversationSessionId()) throw new Error("unavailable");
      reviewSessionId = scope.session_id;
      hostDocument = window.parent.document;
    } catch (_) {
      showError("Office Planner review requires the current same-origin Biggy conversation. Nothing was opened.");
      return false;
    }
    hostDocument.getElementById("office-task-review-dialog")?.close();
    const dialog = hostDocument.createElement("dialog");
    dialog.id = "office-task-review-dialog";
    dialog.setAttribute("aria-label", "Review Office Planner source task");
    dialog.style.cssText = "width:min(900px,94vw);height:85vh;padding:12px;background:#071118;color:#d9e9ed;border:1px solid #305360;border-radius:12px";
    const title = hostDocument.createElement("h2");
    title.textContent = fresh.title;
    const authority = hostDocument.createElement("p");
    authority.className = "meta";
    authority.textContent = `Office Planner · ${fresh.id} · version ${fresh.version} · status ${fresh.status} · source ${fresh.source || "Not provided"}. Review/edit the source task below; viewing does not resolve it. No verified approval package or apply action is attached here.`;
    const close = hostDocument.createElement("button");
    close.type = "button";
    close.textContent = "Return to Workspace";
    close.addEventListener("click", () => dialog.close());
    const frame = hostDocument.createElement("iframe");
    frame.title = "Office Planner source task review";
    frame.src = "/static/office-planner/index.html?" + new URLSearchParams({review_task:fresh.id, review_version:String(fresh.version), review_session:reviewSessionId});
    frame.style.cssText = "display:block;width:100%;height:calc(100% - 150px);border:0";
    dialog.append(title, authority, close, frame);
    dialog.addEventListener("close", () => {
      dialog.remove();
      const scope = window.parent.biggyWorkspaceTaskReviewContext?.();
      if (scope?.profile === 'biggy' && scope.session_id === reviewSessionId
          && parentBiggyConversationSessionId() === reviewSessionId) {
        if (trigger?.isConnected && trigger.getClientRects?.().length) trigger.focus({preventScroll:true});
        refreshOfficePlanner();
      }
    }, {once:true});
    hostDocument.body.appendChild(dialog);
    dialog.showModal();
    return true;
  }

  async function refreshWeather() {
    if (!TodaySources) return;
    todayState.weather = { state: "loading", message: "Checking…" };
    renderReadiness();
    const res = await biggyGet("/api/biggy/pa/weather");
    todayState.weather = TodaySources.classifyWeather(res.status, res.body, res.error);
    todayState.weather.checkedAt = Date.now();
    renderReadiness();
  }

  async function checkMail() {
    if (!TodaySources) return;
    todayState.mail = { state: "loading", message: "Checking mail through Biggy…" };
    renderReadiness();
    const res = await biggyGet("/api/biggy/pa/mail", 30000);
    todayState.mail = TodaySources.classifyMail(res.status, res.body, res.error);
    todayState.mail.checkedAt = Date.now();
    renderReadiness();
  }

  async function checkPhone() {
    if (!TodaySources) return;
    todayState.phone = { state: "loading", message: "Checking phone through Biggy…" };
    renderReadiness();
    renderPhone();
    const res = await biggyGet("/api/biggy/pa/phone-device", 30000);
    todayState.phone = TodaySources.classifyPhone(res.status, res.body, res.error);
    todayState.phone.checkedAt = Date.now();
    renderReadiness();
    renderPhone();
  }

  function renderReadiness() {
    const list = document.getElementById("readiness-list");
    if (!list) return;
    list.innerHTML = "";
    if (!EMBED_ROOT) {
      const li = document.createElement("li");
      li.className = "meta";
      li.textContent = "Calendar, mail, phone and weather readiness come from Biggy; open Workspace inside Biggy.";
      list.appendChild(li);
      return;
    }
    let calendarRow;
    if (calendarState.loading) {
      calendarRow = { state: "loading", message: "Loading selected calendars…" };
    } else if (!calendarState.fetchedAt) {
      calendarRow = { state: "idle", message: "Not loaded yet." };
    } else {
      const problems = calendarProblems();
      const readyCount = calendarState.selected.filter((id) => (calendarState.perSource[id] || {}).state === "ready").length;
      const stale = CalendarOverlay.freshness(calendarState.fetchedAt, Date.now()) === "stale";
      calendarRow = problems.length
        ? { state: "error", message: `${readyCount} of ${calendarState.selected.length} selected calendars loaded — ${problems[0]}` }
        : !calendarState.selected.length
          ? { state: "unknown", message: "No calendars selected." }
          : { state: stale ? "stale" : "ready", message: `${readyCount} calendar${readyCount === 1 ? "" : "s"} · ${calendarState.merged.length} events in view` };
      calendarRow.checkedAt = calendarState.fetchedAt;
    }
    const weather = todayState.weather;
    const weatherMsg = weather.state === "ready" || weather.state === "stale"
      ? `${weather.message}${weather.location ? ` · ${weather.location}` : ""}${weather.source ? ` · ${weather.source}` : ""}` +
        `${weather.updated ? ` · issued ${weather.updated}` : ""}${weather.warning ? ` · ${weather.warning}` : ""}`
      : weather.message;
    const nowMs = Date.now();
    const mailRow = TodaySources && TodaySources.projectCollectionAge
      ? TodaySources.projectCollectionAge(todayState.mail, nowMs)
      : todayState.mail;
    const phoneRow = TodaySources && TodaySources.projectCollectionAge
      ? TodaySources.projectCollectionAge(todayState.phone, nowMs)
      : todayState.phone;
    const rows = [
      ["Calendar", calendarRow],
      ["Weather", Object.assign({}, weather, { message: weatherMsg })],
      ["Mail", mailRow],
      ["Phone", phoneRow],
    ];
    for (const [name, row] of rows) {
      const li = document.createElement("li");
      li.className = `state-${row.state || "unknown"}`;
      const strong = document.createElement("strong");
      strong.textContent = name;
      li.appendChild(strong);
      li.appendChild(document.createTextNode(
        ` ${row.state === "ready" ? "" : `(${String(row.state || "unknown").replace("_", " ")}) `}${row.message || ""}` +
        (row.checkedAt ? ` · ${clockNow(row.checkedAt)}` : "")
      ));
      list.appendChild(li);
    }
  }

  function findWorkspaceTask(id) {
    for (const key of ["timed", "all_day", "unscheduled"]) {
      const hit = ((planner && planner[key]) || []).find((t) => t.id === id);
      if (hit) return hit;
    }
    return null;
  }

  function resolveSelected() {
    if (!selectedContext) return null;
    if (selectedContext.kind === "calendar_event") {
      const ev = calendarState.merged.find((e) => e.key === selectedContext.key);
      return ev ? { kind: "calendar_event", event: ev } : null;
    }
    if (selectedContext.kind === "workspace_task") {
      const task = findWorkspaceTask(selectedContext.id);
      return task ? { kind: "workspace_task", task } : null;
    }
    if (selectedContext.kind === "layer_game") {
      const game = layerState.games.find((g) => g.id === selectedContext.id);
      return game ? { kind: "layer_game", game } : null;
    }
    if (selectedContext.kind === "office_task") {
      const item = (todayState.office.items || []).find((t) => t.id === selectedContext.id);
      return item ? { kind: "office_task", item } : null;
    }
    return null;
  }

  let taskFocusRestore = null;
  function closeTaskFocus() {
    const dialog = document.getElementById('task-focus-dialog');
    const card = document.getElementById('selected-card');
    const restore = taskFocusRestore;
    if (restore && card) restore.parent.appendChild(card);
    taskFocusRestore = null;
    if (dialog) dialog.hidden = true;
    if (restore?.trigger?.isConnected) restore.trigger.focus({preventScroll:true});
  }
  function openTaskFocus(ctx) {
    if (ctx?.kind !== 'workspace_task') return;
    const dialog = document.getElementById('task-focus-dialog');
    const body = document.getElementById('task-focus-body');
    const card = document.getElementById('selected-card');
    if (!dialog || !body || !card) return;
    const trigger = [...document.querySelectorAll('#inbox-list [data-task-id]')].find(e => e.dataset.taskId === ctx.id);
    taskFocusRestore = {parent:card.parentElement, trigger};
    body.appendChild(card);
    dialog.hidden = false;
    document.getElementById('close-task-focus')?.focus({preventScroll:true});
  }
  async function currentChiefPacketTask(task) {
    const generation = ideaUi.uiGeneration;
    const expected = IdeaHandoff.selectionGuard(task);
    if (!expected.ok || currentWorkspaceTaskOrNull()?.id !== task.id) throw new Error('Select this Workspace task again.');
    const rows = await api('/api/v1/tasks');
    const fresh = (rows.tasks || []).find(row => row.id === task.id);
    if (generation !== ideaUi.uiGeneration || currentWorkspaceTaskOrNull()?.id !== task.id)
      throw new Error('Selection changed. Open Prepare for Chief for the current task.');
    if (!IdeaHandoff.isSelectionCurrent(expected.fingerprint, currentWorkspaceTaskOrNull()) ||
        !IdeaHandoff.isSelectionCurrent(expected.fingerprint, fresh))
      throw new Error('This task changed. Refresh Workspace and select it again before preparing or copying.');
    return fresh;
  }

  function selectContext(ctx) {
    closeTaskFocus();
    selectedContext = ctx;
    renderSelectedCard();
    renderCanvas();
    renderTaskSources();
    if (typeof rebindWorkspaceDiscussionForSelection === "function") {
      rebindWorkspaceDiscussionForSelection();
    }
    openTaskFocus(ctx);
  }

  function detailList(pairs) {
    const dl = document.createElement("dl");
    for (const [k, v] of pairs) {
      if (v == null || v === "") continue;
      const dt = document.createElement("dt");
      dt.textContent = k;
      const dd = document.createElement("dd");
      dd.textContent = String(v);
      dl.append(dt, dd);
    }
    return dl;
  }

  function renderSelectedCard() {
    const root = document.getElementById("selected-card");
    if (!root) return;
    root.innerHTML = "";
    const sel = resolveSelected();
    if (!sel) {
      const p = document.createElement("p");
      p.className = "meta";
      p.textContent = selectedContext
        ? "The selected item is no longer in view."
        : "Click an event or task to see its details and source.";
      root.appendChild(p);
      return;
    }
    const title = document.createElement("p");
    title.className = "sel-title";
    const actions = document.createElement("div");
    actions.className = "row";
    if (sel.kind === "calendar_event") {
      const ev = sel.event;
      title.textContent = ev.summary;
      root.appendChild(title);
      const fetched = (calendarState.perSource[ev.calendarId] || {}).fetchedAt;
      root.appendChild(detailList([
        ["When", CalendarOverlay.describeWhen(ev)],
        ["Calendar", ev.calendarSummary],
        ["Also on", ev.alsoOn.map((a) => a.calendarSummary).join(", ")],
        ["Repeats", ev.recurringInstance ? "Occurrence of a repeating event" : ""],
        ["Where", ev.location],
        ["Status", ev.status && ev.status !== "confirmed" ? ev.status : ""],
        ["Fetched", fetched ? `${clockNow(fetched)} (${CalendarOverlay.freshness(fetched, Date.now())})` : ""],
      ]));
      if (ev.description) {
        const desc = document.createElement("div");
        desc.className = "sel-desc";
        desc.textContent = ev.description.length > 1200 ? `${ev.description.slice(0, 1200)}…` : ev.description;
        root.appendChild(desc);
      }
      const ids = document.createElement("p");
      ids.className = "sel-ids";
      ids.textContent = `source ${ev.calendarId} · event ${ev.eventId}`;
      root.appendChild(ids);
      if (/^https:\/\/(www\.google\.com\/calendar|calendar\.google\.com)\//.test(ev.url)) {
        const link = document.createElement("a");
        link.href = ev.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.className = "small-link";
        link.textContent = "Open in Google Calendar ↗";
        actions.appendChild(link);
      }
      const note = document.createElement("p");
      note.className = "meta";
      note.textContent = "Read-only here. Changes are made in Google Calendar.";
      root.append(actions, note);
      return;
    }
    if (sel.kind === "layer_game") {
      renderGameDetail(root, title, sel.game);
      return;
    }
    if (sel.kind === "workspace_task") {
      const t = sel.task;
      const wait = TodaySources
        ? TodaySources.presentWorkspaceWaiting(t)
        : { owner: "Unknown", waitingParty: "Unknown", nextAction: "Unknown", evidence: "Unknown", sourceUpdated: "Unknown" };
      title.textContent = t.title;
      root.appendChild(title);
      root.appendChild(detailList([
        ["Source", "Workspace (edited here)"],
        ["Status", t.status],
        ["When", t.all_day ? `All day · ${String(t.scheduled_start || t.due_on || "").slice(0, 10)}` :
          t.scheduled_start ? `${t.scheduled_start.replace("T", " ").slice(0, 16)}–${String(t.scheduled_end || "").slice(11, 16)}` : "Unscheduled"],
        ["Due", t.due_on],
        ["Priority", t.priority],
        ["Origin", t.provenance],
        ["Revision", t.revision],
        ["Owner", wait.owner],
        ["Waiting on", wait.waitingParty],
        ["Next action", wait.nextAction],
        ["Evidence", wait.evidence],
        ["Source updated", wait.sourceUpdated],
      ]));
      const notesHead = document.createElement("span");
      notesHead.className = "sel-subhead";
      notesHead.textContent = "Idea notes";
      root.appendChild(notesHead);
      const notesEl = document.createElement("div");
      notesEl.className = "sel-desc";
      notesEl.textContent = t.notes && String(t.notes).trim() ? String(t.notes) : "(none yet)";
      root.appendChild(notesEl);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "secondary small";
      btn.textContent = t.status === "done" ? "Reopen" : "Mark complete";
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          await command(t.status === "done" ? "reopen_task" : "complete_task", { task_id: t.id, revision: t.revision });
          await refresh();
          showError("");
        } catch (err) {
          showError(err.message || String(err));
          btn.disabled = false;
        }
      });
      actions.appendChild(btn);
      if (IdeaHandoff) {
        const handoffBtn = document.createElement("button");
        handoffBtn.type = "button";
        handoffBtn.className = "secondary small";
        handoffBtn.textContent = "Prepare for Chief";
        handoffBtn.addEventListener("click", () => openIdeaHandoff(t));
        const decisionBtn = document.createElement("button");
        decisionBtn.type = "button";
        decisionBtn.className = "secondary small";
        decisionBtn.textContent = "Record decision";
        decisionBtn.addEventListener("click", () => openIdeaDecision(t));
        actions.append(handoffBtn, decisionBtn);
      }
      const resolution = document.createElement("p");
      resolution.className = "meta";
      resolution.textContent = "Record decision saves a reviewed resolution in this task's notes. It does not approve or execute changes. No verified approval/apply package is attached here.";
      root.append(actions, resolution);
      return;
    }
    const item = sel.item;
    const wait = TodaySources
      ? TodaySources.presentOfficeWaiting(item)
      : { owner: "Unknown", waitingParty: item.waitingOn || "Not provided", nextAction: "Unknown", evidence: "Unknown", sourceUpdated: item.sourceUpdated || "Unknown" };
    const collected = TodaySources
      ? TodaySources.collectionCheckedLabel(todayState.office && todayState.office.checkedAt)
      : "";
    title.textContent = item.title;
    root.appendChild(title);
    root.appendChild(detailList([
      ["Source", "Office Planner (read-only here)"],
      ["Record ID", item.id],
      ["Version", item.version],
      ["Source reference", item.source || "Not provided"],
      ["Status", item.status],
      ["Due", `${item.due}${item.overdue ? " · overdue" : ""}`],
      ["Repeats", item.recurrence !== "none" ? item.recurrence : ""],
      ["Priority", item.priority],
      ["Project", item.project],
      ["Owner", wait.owner],
      ["Waiting on", wait.waitingParty],
      ["Next action", wait.nextAction],
      ["Evidence", wait.evidence],
      ["Source updated", wait.sourceUpdated],
      ["Collected", collected],
    ]));
    const note = document.createElement("p");
    note.className = "meta";
    note.textContent = `Source resolution status: ${item.status}. Review the existing task and explicitly save any notes/status changes in Office Planner. No verified approval package is attached; applying approved changes is unavailable here.`;
    const review = document.createElement("button");
    review.type = "button";
    review.className = "secondary small";
    review.textContent = "Review source task";
    review.addEventListener("click", () => openOfficeTaskReview(item, review));
    actions.appendChild(review);
    root.append(actions, note);
  }

  /** Current selection for other local surfaces; read-only snapshot. */
  window.BiggyWorkspaceSelection = Object.freeze({
    get() {
      const sel = resolveSelected();
      if (!sel) return null;
      if (sel.kind === "calendar_event") {
        const ev = sel.event;
        return { kind: sel.kind, calendarId: ev.calendarId, eventId: ev.eventId, summary: ev.summary, start: ev.startRaw, end: ev.endRaw };
      }
      if (sel.kind === "workspace_task") return { kind: sel.kind, id: sel.task.id, title: sel.task.title, status: sel.task.status };
      if (sel.kind === "layer_game") {
        return { kind: sel.kind, layer: sel.game.layer, id: sel.game.id, opponent: sel.game.opponent, date: sel.game.date, revision: sel.game.revision };
      }
      return { kind: sel.kind, id: sel.item.id, title: sel.item.title, status: sel.item.status };
    },
  });

  function openHalGlass() {
    if (!EMBED_ROOT) return;
    const dialog = document.getElementById("hal-glass-dialog");
    const frame = document.getElementById("hal-glass-frame");
    const link = document.getElementById("hal-glass-link");
    if (!dialog || !frame || !link) return;
    frame.src = link.href;
    dialog.hidden = false;
    document.getElementById("close-hal-glass")?.focus({ preventScroll: true });
  }

  function closeHalGlass() {
    const dialog = document.getElementById("hal-glass-dialog");
    const frame = document.getElementById("hal-glass-frame");
    if (frame) frame.src = "about:blank";
    if (dialog) dialog.hidden = true;
    restoreToolbarFocus();
  }

  // —— Idea handoff / reviewed decision (local Workspace tasks only) ——
  // Explicit owner copy + confirm-save only. Never claims sent/connected/read.
  // New discussions target Biggy; legacy Chief outbox reads and receipts stay historical.
  const ideaUi = {
    handoffFingerprint: null,
    outboxRequestId: null,
    outboxRequest: null,
    outboxList: [],
    outboxSending: false,
    outboxBusy: false,
    uiGeneration: 0,
    questionDraftByTaskId: Object.create(null),
    conversationCopy: "",
    drawerConversationCopy: "",
    topConversationCopy: "",
    conversationRefreshToken: 0,
    outboxBusyEpoch: 0,
    topChiefScopeId: null,
    topChiefRequestId: null,
    topChiefRequest: null,
    topChiefBusy: false,
    relayInstanceId:
      IdeaHandoff && typeof IdeaHandoff.newRelayInstanceId === "function"
        ? IdeaHandoff.newRelayInstanceId()
        : "relay_" + String(Date.now()),
  };
  const ideaDecision =
    IdeaHandoff && typeof IdeaHandoff.createDecisionController === "function"
      ? IdeaHandoff.createDecisionController({
          getElementById: (id) => document.getElementById(id),
          getTask: () => currentWorkspaceTaskOrNull(),
          api,
          refresh,
          showError,
          now: () => new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
        })
      : null;

  function currentWorkspaceTaskOrNull() {
    const sel = resolveSelected();
    return sel && sel.kind === "workspace_task" ? sel.task : null;
  }

  function taskSourcesDiscussionModuleContext() {
    return Object.freeze({module:'workspace',scope_id:'task_sources',source:'task_sources',provenance:'owner_gui'});
  }

  function taskSourcesContextScopeKey(context) {
    const selected=context?.selected;
    if(selected?.namespace==='office_planner') return `office_planner:${selected.record_id}:${selected.revision}`;
    if(selected?.namespace==='workspace_task') return `${selected.record_id}:${selected.revision}`;
    return `task_sources:${context?.view?.focus_date || focusDate}:${context?.view?.view || view}`;
  }

  function workspaceDiscussionScopeFromSnapshot(snapshot) {
    if(snapshot?.task_sources_context?.schema==='task-sources-context-v1') return taskSourcesContextScopeKey(snapshot.task_sources_context);
    return DiscussionUi?.scopeKeyFromSnapshot ? DiscussionUi.scopeKeyFromSnapshot(snapshot)
      : `${snapshot?.task_id || 'workspace_general'}:${Number(snapshot?.revision) || 0}`;
  }

  function captureTaskSourcesContext() {
    const identity=/^[A-Za-z0-9_-]{1,100}$/;
    const date=/^\d{4}-\d{2}-\d{2}$/;
    const positive=value=>Number.isSafeInteger(value) && value>0;
    const count=value=>Number.isSafeInteger(value) && value>=0 ? value : null;
    const days=visibleDays().slice();
    if(!['day','week','month'].includes(view) || typeof focusDate!=='string' || !date.test(focusDate)
        || days.length>42 || days.some(day=>typeof day!=='string' || !date.test(day)) || new Set(days).size!==days.length)
      throw new Error('Task Sources view changed or is unavailable. Your question is retained.');
    function records(rows,revisionField,limit) {
      const byId=new Map();let invalid=0;
      for(const row of rows.slice(0,limit)) {
        if(typeof row?.id!=='string' || !identity.test(row.id) || !positive(row[revisionField])) {invalid++;continue;}
        if(byId.has(row.id)) {
          if(byId.get(row.id)?.revision!==row[revisionField]) {byId.set(row.id,null);invalid++;}
          continue;
        }
        byId.set(row.id,{record_id:row.id,revision:row[revisionField]});
      }
      return {records:[...byId.values()].filter(Boolean).sort((a,b)=>a.record_id.localeCompare(b.record_id)),invalid};
    }
    const workspaceRows=['timed','all_day','unscheduled'].flatMap(key=>Array.isArray(planner?.[key]) ? planner[key] : []);
    const office=todayState.office || {};
    const officeRows=Array.isArray(office.items) ? office.items : [];
    const ws=records(workspaceRows,'revision',200), op=records(officeRows,'version',8);
    const officeState=['ready','idle','loading','error'].includes(office.state) ? office.state : 'error';
    const brief=planner?.brief || {}, counts=office.counts || {};
    const selected=resolveSelected();let selectedIdentity=null;
    if(selected?.kind==='workspace_task' || selected?.kind==='office_task') {
      const isOffice=selected.kind==='office_task', row=isOffice ? selected.item : selected.task;
      const revision=row?.[isOffice?'version':'revision'];
      if(typeof row?.id!=='string' || !identity.test(row.id) || !positive(revision))
        throw new Error('The selected Task Sources record has no valid source version. Refresh and review it before asking. Your question is retained.');
      selectedIdentity={namespace:isOffice?'office_planner':'workspace_task',record_id:row.id,revision};
    }
    const context={schema:'task-sources-context-v1',surface:'task_sources',
      view:{focus_date:focusDate,view,visible_days:days},selected:selectedIdentity,
      collections:[
        {namespace:'workspace_task',revision_field:'revision',state:planner?'ready':'idle',client_checked_at_ms:null,source_time:null,
          filter:{kind:'workspace_planner_view',focus_date:focusDate,view,visible_days:days.slice()},records:ws.records,
          summary_counts:{open:count(brief.open_count),scheduled:count(brief.scheduled_count),unscheduled:count(brief.unscheduled_count)},
          total_known:planner?workspaceRows.length:null,included_count:ws.records.length,truncated:workspaceRows.length>200,
          partial:!planner || workspaceRows.length>200 || ws.invalid>0,invalid_identity_count:ws.invalid},
        {namespace:'office_planner',revision_field:'version',state:officeState,
          client_checked_at_ms:positive(office.checkedAt)?office.checkedAt:null,
          source_time:typeof office.serverTime==='string' && office.serverTime.length>0 && office.serverTime.length<=100 ? office.serverTime : null,
          filter:{kind:'office_task_sources_view',statuses:['open','waiting'],visible_days:days.slice(),include_overdue:true,render_limit:8},records:op.records,
          summary_counts:{active:count(counts.active),due:count(counts.due),overdue:count(counts.overdue),waiting:count(counts.waiting)},
          total_known:officeState==='idle'?null:officeRows.length,included_count:op.records.length,truncated:officeRows.length>8,
          partial:officeState!=='ready' || officeRows.length>8 || op.invalid>0,invalid_identity_count:op.invalid}
      ]};
    if(new TextEncoder().encode(JSON.stringify(context)).length>32768)
      throw new Error('Task Sources context exceeds its bounded handoff. Your question is retained.');
    function freeze(value) {if(value && typeof value==='object') {Object.values(value).forEach(freeze);Object.freeze(value);}return value;}
    return freeze(context);
  }

  function rememberHandoffDraft(taskId, question) {
    const id = String(taskId || "").trim();
    if (!id) return;
    const q = String(question == null ? "" : question);
    if (q.trim()) ideaUi.questionDraftByTaskId[id] = q;
    else delete ideaUi.questionDraftByTaskId[id];
  }

  function recallHandoffDraft(taskId) {
    const id = String(taskId || "").trim();
    return id ? String(ideaUi.questionDraftByTaskId[id] || "") : "";
  }

  function ensureRelayInstanceField() {
    const relayEl = document.getElementById("chief-outbox-relay-id");
    if (!relayEl) return ideaUi.relayInstanceId;
    if (!relayEl.value.trim()) relayEl.value = ideaUi.relayInstanceId;
    else ideaUi.relayInstanceId = relayEl.value.trim();
    return relayEl.value.trim();
  }

  function fillOutboxSelect(requests, selectedId) {
    const sel = document.getElementById("chief-outbox-select");
    if (!sel) return;
    sel.innerHTML = "";
    const list = Array.isArray(requests) ? requests : [];
    ideaUi.outboxList = list;
    if (!list.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "(no outbox requests)";
      sel.appendChild(opt);
      return;
    }
    for (const req of list) {
      const opt = document.createElement("option");
      opt.value = req.request_id;
      opt.textContent = `${req.state} · ${req.request_id} · rev ${req.task_revision}`;
      if (selectedId && req.request_id === selectedId) opt.selected = true;
      sel.appendChild(opt);
    }
  }

  function renderOutboxInspector(request, { bump = false } = {}) {
    const section = document.getElementById("chief-outbox-inspector");
    const body = document.getElementById("chief-outbox-inspect-body");
    const status = document.getElementById("chief-outbox-inspect-status");
    const hashEl = document.getElementById("chief-outbox-corr-hash");
    const targetEl = document.getElementById("chief-outbox-corr-target");
    if (!section || !body) return;
    if (bump) ideaUi.uiGeneration += 1;
    if (!request) {
      section.hidden = true;
      ideaUi.outboxRequestId = null;
      ideaUi.outboxRequest = null;
      return;
    }
    ideaUi.outboxRequestId = request.request_id;
    ideaUi.outboxRequest = request;
    section.hidden = false;
    ensureRelayInstanceField();
    body.textContent = IdeaHandoff
      ? IdeaHandoff.formatOutboxInspector(request)
      : JSON.stringify(request, null, 2);
    if (hashEl) hashEl.value = request.payload_hash || "";
    if (targetEl) {
      targetEl.value =
        request.target_chief_id ||
        (IdeaHandoff && IdeaHandoff.FIXED_CHIEF_TARGET) ||
        "";
    }
    if (status) {
      const holder = request.claim_holder || "(none)";
      const resume =
        IdeaHandoff && IdeaHandoff.sameHolderResumeAllowed
          ? IdeaHandoff.sameHolderResumeAllowed(request, ensureRelayInstanceField())
          : false;
      const replyLabel =
        (IdeaHandoff && IdeaHandoff.replyStatusLabel
          ? IdeaHandoff.replyStatusLabel(request)
          : request.assistant_reply_label) || "";
      status.textContent =
        `state=${request.state} · claim_holder=${holder}` +
        (resume ? " · same-holder resume OK" : "") +
        (replyLabel ? ` · ${replyLabel}` : "") +
        ` · relay_availability=${request.relay_availability || "UNKNOWN"}` +
        ` · queued=${request.queued_at || "—"} · claimed=${request.claimed_at || "—"}` +
        ` · receipt=${request.acknowledged_at || "—"} · ` +
        (request.relay_dependency || "Relay availability: UNKNOWN");
    }
    const holderLine = document.getElementById("chief-outbox-holder-line");
    if (holderLine) {
      holderLine.textContent =
        `claim_holder: ${request.claim_holder || "(none)"}` +
        (request.state === "ambiguous"
          ? " · ambiguous recovery needs this exact holder + native turn + readback evidence"
          : "");
    }
    fillOutboxSelect(ideaUi.outboxList.length ? ideaUi.outboxList : [request], request.request_id);
  }

  function setChiefOutboxPausedBanner(visible) {
    const el = document.getElementById("chief-outbox-paused-banner");
    if (!el) return;
    const text =
      (IdeaHandoff && IdeaHandoff.OUTBOX_PAUSED_BANNER) ||
      "Chief outbox paused; queued requests and receipts retained; no automatic resend";
    el.textContent = text;
    el.hidden = !visible;
  }

  function refreshHandoffPreview() {
    if (!IdeaHandoff) return;
    const preview = document.getElementById("idea-handoff-preview");
    const question = document.getElementById("idea-handoff-question");
    const status = document.getElementById("idea-handoff-status");
    if (!preview || !question) return;
    const task = currentWorkspaceTaskOrNull();
    if (!IdeaHandoff.isSelectionCurrent(ideaUi.handoffFingerprint, task)) {
      if (status) {
        status.textContent =
          "Selected task changed or was updated — close and open Prepare for Chief again.";
      }
      return;
    }
    rememberHandoffDraft(task.id, question.value);
    const built = IdeaHandoff.formatHandoffText(task, question.value);
    if (built.ok) preview.value = built.text;
    // Everyday #idea-handoff-status stays short/plain. OUTBOX_RELAY_HINT stays under Details.
    if (status) {
      status.textContent = built.ok
        ? "Draft ready for Chief. Review and copy it into your existing external Chief conversation; no in-GUI send is available."
        : built.error || "Enter a question to prepare the handoff.";
    }
  }

  function clearChiefConversationSurface(message) {
    const cleared =
      IdeaHandoff && IdeaHandoff.clearConversationProjection
        ? IdeaHandoff.clearConversationProjection()
        : { text: "", copyText: "", status: "Conversation cleared.", hidden: true };
    const pre = document.getElementById("chief-outbox-conversation");
    const status = document.getElementById("chief-outbox-conversation-status");
    if (pre) {
      pre.textContent = "";
      pre.hidden = Boolean(cleared.hidden);
    }
    if (status) status.textContent = message || cleared.status || "";
    ideaUi.conversationCopy = "";
  }

  async function openIdeaHandoff(task) {
    if (!IdeaHandoff) return;
    try { task = await currentChiefPacketTask(task); } catch (err) { showError(err.message || String(err)); return; }
    closeTaskFocus();
    const guard = IdeaHandoff.selectionGuard(task);
    if (!guard.ok) {
      showError(guard.error);
      return;
    }
    ideaUi.uiGeneration += 1;
    ideaUi.handoffFingerprint = guard.fingerprint;
    clearChiefConversationSurface("Conversation cleared — new handoff task.");
    const dialog = document.getElementById("idea-handoff-dialog");
    const question = document.getElementById("idea-handoff-question");
    const preview = document.getElementById("idea-handoff-preview");
    const status = document.getElementById("idea-handoff-status");
    const meta = document.getElementById("idea-handoff-meta");
    if (!dialog || !question || !preview) return;
    ensureRelayInstanceField();
    question.value = recallHandoffDraft(guard.task.id);
    preview.value = [
      "Workspace idea handoff (manual paste)",
      `Source: ${IdeaHandoff.SOURCE_LABEL}`,
      `Task ID: ${guard.task.id}`,
      `Revision: ${guard.task.revision}`,
      `Title: ${guard.task.title}`,
      `Provenance: ${guard.task.provenance || "unknown"}`,
      "Notes:",
      guard.task.notes || "(none)",
      "",
      "Owner question:",
      question.value || "",
      "",
      IdeaHandoff.MANUAL_HANDOFF_HINT,
    ].join("\n");
    if (status) {
      status.textContent = question.value.trim()
        ? "Retained question draft restored — review before copying for Chief."
        : "Write your question, then copy the versioned packet into your existing external Chief conversation. This does not send.";
    }
    if (meta) {
      const title = String(guard.task.title || "").trim() || "Selected task";
      meta.textContent = `${title} — Chief packet preparation only. Copy into your existing Chief conversation; automated delivery is unavailable.`;
    }
    if (question.value.trim()) refreshHandoffPreview();
    dialog.hidden = false;
    question.focus({ preventScroll: true });
  }

  function closeIdeaHandoff() {
    const dialog = document.getElementById("idea-handoff-dialog");
    const question = document.getElementById("idea-handoff-question");
    const pinnedTaskId = ideaUi.handoffFingerprint?.id;
    if (pinnedTaskId && question) rememberHandoffDraft(pinnedTaskId, question.value);
    if (dialog) dialog.hidden = true;
    ideaUi.handoffFingerprint = null;
    if (selectedContext?.kind === 'workspace_task' && selectedContext.id === pinnedTaskId) openTaskFocus(selectedContext);
    ideaUi.uiGeneration += 1;
    clearChiefConversationSurface("Conversation cleared — handoff closed.");
  }

  async function sendIdeaToChief() {
    const status=document.getElementById('idea-handoff-status');
    if (status) status.textContent='Chief automated delivery is unavailable. Review and copy the packet into your existing external Chief conversation.';
  }

  async function loadChiefOutbox() {
    if (!IdeaHandoff) return;
    const status = document.getElementById("idea-handoff-status");
    const inspectStatus = document.getElementById("chief-outbox-inspect-status");
    const section = document.getElementById("chief-outbox-inspector");
    const gen = ideaUi.uiGeneration;
    try {
      const payload = await api("/api/v1/chief-outbox");
      if (gen !== ideaUi.uiGeneration) return;
      const requests = (payload && payload.requests) || [];
      ideaUi.outboxList = requests;
      if (section) section.hidden = false;
      ensureRelayInstanceField();
      fillOutboxSelect(requests, ideaUi.outboxRequestId);
      if (!requests.length) {
        renderOutboxInspector(null);
        if (section) section.hidden = false;
        fillOutboxSelect([]);
        if (status) status.textContent = "Outbox empty — nothing queued.";
        if (inspectStatus) inspectStatus.textContent = "No requests loaded.";
        return;
      }
      const selected =
        requests.find((r) => r.request_id === ideaUi.outboxRequestId) || requests[0];
      renderOutboxInspector(selected);
      if (status) status.textContent = `Loaded ${requests.length} outbox request(s).`;
    } catch (err) {
      if (gen !== ideaUi.uiGeneration) return;
      const msg = err && err.message ? err.message : String(err);
      if (status) status.textContent = `Load outbox failed: ${msg}`;
      if (inspectStatus) inspectStatus.textContent = msg;
    }
  }

  function onOutboxSelectChange() {
    const sel = document.getElementById("chief-outbox-select");
    if (!sel || !sel.value) return;
    const req = ideaUi.outboxList.find((r) => r.request_id === sel.value);
    if (req) renderOutboxInspector(req, { bump: true });
  }

  async function copyIdeaHandoff() {
    if (!IdeaHandoff) return;
    const preview = document.getElementById("idea-handoff-preview");
    const question = document.getElementById("idea-handoff-question");
    const status = document.getElementById("idea-handoff-status");
    const task = currentWorkspaceTaskOrNull();
    if (!IdeaHandoff.isSelectionCurrent(ideaUi.handoffFingerprint, task)) {
      if (status) {
        status.textContent =
          "Selected task changed or was updated — close and open Prepare for Chief again.";
      }
      return;
    }
    try { await currentChiefPacketTask(task); } catch (err) { if (status) status.textContent=err.message || String(err); return; }
    const validatedQuestion = IdeaHandoff.formatHandoffText(task, question ? question.value : '');
    if (!validatedQuestion.ok) { if (status) status.textContent=validatedQuestion.error; return; }
    let text = preview && preview.value.trim() ? preview.value : "";
    if (!text) {
      const built = IdeaHandoff.formatHandoffText(task, question ? question.value : "");
      if (!built.ok) {
        if (status) status.textContent = built.error;
        return;
      }
      text = built.text;
      if (preview) preview.value = text;
    }
    let copied = false;
    let errMsg = "";
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(text);
        copied = true;
      } else {
        errMsg = "clipboard API unavailable";
      }
    } catch (err) {
      errMsg = err && err.message ? err.message : String(err);
    }
    const result = IdeaHandoff.classifyClipboardResult(copied, errMsg);
    if (status) status.textContent = result.message;
    if (result.fallbackSelectable && preview) {
      preview.focus({ preventScroll: true });
      preview.select();
    }
  }

  async function outboxAction(verb, extra) {
    const requestId = ideaUi.outboxRequestId;
    const status = document.getElementById("chief-outbox-inspect-status");
    const relayId = ensureRelayInstanceField();
    if (!requestId) {
      if (status) status.textContent = "No outbox request selected — use Load outbox or Send.";
      return;
    }
    if (!relayId) {
      if (status) status.textContent = "Relay instance id is required.";
      return;
    }
    const corr = IdeaHandoff
      ? IdeaHandoff.buildReceiptCorrelation(ideaUi.outboxRequest)
      : { ok: false, error: "helper unavailable" };
    const body = Object.assign({ relay_id: relayId }, extra || {});
    if (verb === "delivered" || verb === "acknowledged" || verb === "reply") {
      if (!corr.ok) {
        if (status) status.textContent = corr.error;
        return;
      }
      body.payload_hash = corr.payload_hash;
      body.target_chief_id = corr.target_chief_id;
      if ((verb === "acknowledged" || verb === "reply") && !body.native_turn_id) {
        body.native_turn_id = corr.native_turn_id;
      }
      if (verb === "reply" && !body.response_id && ideaUi.outboxRequest) {
        body.response_id = ideaUi.outboxRequest.response_id || "";
      }
    }
    const active = {
      uiGeneration: ideaUi.uiGeneration,
      requestId,
      fingerprint: ideaUi.handoffFingerprint,
    };
    if (ideaUi.outboxBusy) {
      if (status) status.textContent = "Outbox action already in progress.";
      return;
    }
    ideaUi.outboxBusy = true;
    try {
      const payload = await api(`/api/v1/chief-outbox/${encodeURIComponent(requestId)}/${verb}`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      const gate = IdeaHandoff.shouldApplyOutboxUi(active, {
        uiGeneration: ideaUi.uiGeneration,
        requestId: ideaUi.outboxRequestId,
        fingerprint: ideaUi.handoffFingerprint,
      });
      if (!gate.applyUi) return;
      if (payload && payload.request) {
        ideaUi.outboxList = ideaUi.outboxList.map((r) =>
          r.request_id === payload.request.request_id ? payload.request : r
        );
        renderOutboxInspector(payload.request);
      } else if (status) status.textContent = `${verb} recorded.`;
    } catch (err) {
      const gate = IdeaHandoff.shouldApplyOutboxUi(active, {
        uiGeneration: ideaUi.uiGeneration,
        requestId: ideaUi.outboxRequestId,
        fingerprint: ideaUi.handoffFingerprint,
      });
      if (gate.applyUi && status) {
        status.textContent = err && err.message ? err.message : String(err);
      }
    } finally {
      ideaUi.outboxBusy = false;
    }
  }

  async function refreshConversationChain() {
    const status = document.getElementById("chief-outbox-conversation-status");
    const pre = document.getElementById("chief-outbox-conversation");
    const task = currentWorkspaceTaskOrNull();
    if (!IdeaHandoff || !IdeaHandoff.shouldApplyConversationRefresh) {
      if (status) status.textContent = "Conversation helpers unavailable.";
      return;
    }
    if (!task || !task.id) {
      if (status) status.textContent = "Select a Workspace task before refreshing conversation.";
      if (pre) pre.textContent = "";
      ideaUi.conversationCopy = "";
      return;
    }
    const refreshToken = IdeaHandoff.beginConversationRefresh(ideaUi);
    const active = IdeaHandoff.captureOutboxUiContext(ideaUi, task, { refreshToken });
    if (status) status.textContent = "Refreshing conversation (manual)…";
    if (pre) pre.hidden = false;
    try {
      const payload = await api(
        `/api/v1/chief-outbox?task_id=${encodeURIComponent(active.taskId)}`
      );
      const liveTask = currentWorkspaceTaskOrNull();
      const live = IdeaHandoff.captureOutboxUiContext(ideaUi, liveTask, {
        refreshToken: ideaUi.conversationRefreshToken,
      });
      const gate = IdeaHandoff.shouldApplyConversationRefresh(active, live);
      if (!gate.applyUi) return;
      if (payload && liveTask && liveTask.title) payload.task_title = liveTask.title;
      const formatted = IdeaHandoff.formatConversationChain(payload);
      if (pre) {
        pre.textContent = formatted.text || "";
        pre.hidden = false;
      }
      if (IdeaHandoff.setDrawerConversationCopy) IdeaHandoff.setDrawerConversationCopy(ideaUi, formatted.copyText || formatted.text || "");
      else ideaUi.drawerConversationCopy = formatted.copyText || formatted.text || "";
      ideaUi.conversationCopy = ideaUi.drawerConversationCopy;
      if (status) {
        status.textContent =
          "Conversation refreshed. Full question and reply text shown when recorded. Copy available — refresh does not send a new question.";
      }
    } catch (err) {
      const liveTask = currentWorkspaceTaskOrNull();
      const live = IdeaHandoff.captureOutboxUiContext(ideaUi, liveTask, {
        refreshToken: ideaUi.conversationRefreshToken,
      });
      const gate = IdeaHandoff.shouldApplyConversationRefresh(active, live);
      if (!gate.applyUi) return;
      if (pre) pre.textContent = "";
      if (IdeaHandoff.setDrawerConversationCopy) IdeaHandoff.setDrawerConversationCopy(ideaUi, "");
      else ideaUi.drawerConversationCopy = "";
      ideaUi.conversationCopy = "";
      if (status) {
        status.textContent = `Conversation refresh failed: ${
          err && err.message ? err.message : String(err)
        }`;
      }
    }
  }

  async function queueFollowUp() {
    const status=document.getElementById('chief-outbox-conversation-status');
    if (status) status.textContent='This is retained Chief history only. Prepare and copy a new question for the existing external Chief conversation.';
  }

  async function copyConversationChain() {
    const status = document.getElementById("chief-outbox-conversation-status");
    const text = ideaUi.drawerConversationCopy || ideaUi.conversationCopy || "";
    if (!text) {
      if (status) status.textContent = "Refresh conversation before copying.";
      return;
    }
    let copied = false;
    let errMsg = "";
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        copied = true;
      }
    } catch (err) {
      errMsg = err && err.message ? err.message : String(err);
    }
    if (!copied) {
      const pre = document.getElementById("chief-outbox-conversation");
      if (pre) {
        const range = document.createRange();
        range.selectNodeContents(pre);
        const sel = window.getSelection();
        if (sel) {
          sel.removeAllRanges();
          sel.addRange(range);
        }
      }
      if (status) {
        status.textContent =
          `Clipboard unavailable — select the conversation text and copy manually. ${errMsg || ""}`.trim();
      }
      return;
    }
    if (status) status.textContent = "Conversation copied as plain text.";
  }


  function paintTopChiefPanel(formatted, statusText) {
    const panel = document.getElementById("chief-top-panel");
    const pre = document.getElementById("chief-top-conversation");
    const diag = document.getElementById("chief-top-diagnostics-body");
    const status = document.getElementById("chief-top-status");
    const everyday =
      (formatted && (formatted.everydayText || formatted.text)) || "";
    if (pre) pre.textContent = everyday;
    const hint = document.getElementById("chief-top-summary-hint");
    if (hint) {
      const t = everyday.trim();
      hint.textContent = t
        ? `— ${t.length > 56 ? `${t.slice(0, 56)}…` : t}`
        : "";
    }
    if (diag) {
      diag.textContent =
        (formatted && formatted.diagnosticsText) ||
        "No technical receipt fields loaded yet.";
    }
    const copy = (formatted && (formatted.copyText || formatted.everydayText || formatted.text)) || "";
    if (IdeaHandoff && IdeaHandoff.setTopConversationCopy) {
      IdeaHandoff.setTopConversationCopy(ideaUi, copy);
    } else {
      ideaUi.topConversationCopy = copy;
    }
    if (status) status.textContent = statusText || "";
  }

  async function refreshTopChiefConversation() {
    if (!IdeaHandoff || !IdeaHandoff.runTopChiefRefreshCaller) return;
    const status = document.getElementById("chief-top-status");
    const result = await IdeaHandoff.runTopChiefRefreshCaller({
      ui: ideaUi,
      getSelectedTask: () => currentWorkspaceTaskOrNull(),
      api: async (path) => api(path),
    });
    if (!result.applyUi) return;
    paintTopChiefPanel(
      result.formatted,
      "Showing retained Chief conversation. Refresh anytime — this does not send a new question. Search never sends a question."
    );
    if (result.showError && status) {
      status.textContent = result.error || "Refresh failed.";
    }
  }

  const DiscussionPanel = window.BiggyWorkspaceDiscussionPanel || null;
  const DiscussionUi = window.BiggyWorkspaceDiscussionUi || null;
  const DiscussionEmbed = window.BiggyWorkspaceDiscussionEmbed || null;
  const DiscussionCaller = window.BiggyWorkspaceDiscussionCaller || null;
  const biggyDiscussionUi = DiscussionUi && DiscussionUi.createDiscussionUiState
    ? DiscussionUi.createDiscussionUiState()
    : { byKey: {}, activeCacheKey: "", activeConversationSessionId: "" };
  let biggyDiscussionPanelRevealed = false;

  function parentBiggyConversationSessionId() {
    if (DiscussionEmbed && DiscussionEmbed.resolveParentSessionId) {
      return DiscussionEmbed.resolveParentSessionId(window.parent);
    }
    try {
      const parent = window.parent;
      if (!parent || parent === window) return "";
      if (typeof parent.biggyWorkspaceParentSessionId === "function") {
        return String(parent.biggyWorkspaceParentSessionId() || "").trim();
      }
    } catch (_err) {
      return "";
    }
    return "";
  }

  function workspaceDiscussionScopeKey() {
    const selected=resolveSelected();
    if(selected?.kind==='office_task') return `office_planner:${selected.item.id}:${selected.item.version}`;
    const task=currentWorkspaceTaskOrNull();
    return task ? `${task.id}:${task.revision}` : `task_sources:${focusDate}:${view}`;
  }

  function paintBiggyDiscussion(state, options = {}) {
    const reveal = !!options.reveal;
    if (!reveal && !biggyDiscussionPanelRevealed) return;
    if (reveal) biggyDiscussionPanelRevealed = true;
    // Presentation only: existing reducer and exact dispatch/reconciliation stay authoritative.
    const dialogue = window.parent.__biggyLiveDialogue;
    if (!dialogue || typeof dialogue.showWorkspaceDiscussion !== "function") return;
    dialogue.showWorkspaceDiscussion(state, {
      reveal,
      refresh: refreshBiggyDiscussion,
      renderReply: DiscussionPanel && DiscussionPanel.renderMarkdownBlocks,
      formatTiming: DiscussionPanel && DiscussionPanel.formatTimingMeta,
      restoreFocus: () => document.getElementById("command-input")?.focus(),
    });
  }

  function dispatchBiggyDiscussion(action) {
    const currentScopeKey = workspaceDiscussionScopeKey();
    const currentSessionId = parentBiggyConversationSessionId();
    const currentUiEpoch = Number(ideaUi.uiGeneration) || 0;
    const reconciled =
      DiscussionEmbed && DiscussionEmbed.reconcileDiscussionDispatch
        ? DiscussionEmbed.reconcileDiscussionDispatch(action, {
            currentScopeKey,
            currentSessionId,
            currentUiEpoch,
          })
        : action;
    const scopeKey = String(reconciled?.scopeKey || currentScopeKey);
    const conversationSessionId = String(
      reconciled?.conversationSessionId || currentSessionId,
    ).trim();
    const type = String(reconciled?.type || "");
    const reveal =
      type === "ask_start" ||
      type === "ask_success" ||
      type === "ask_pending" ||
      type === "refresh_pending" ||
      type === "refresh_start" ||
      type === "refresh_success";
    const payload = { ...reconciled, scopeKey, conversationSessionId };
    const view =
      DiscussionUi && DiscussionUi.reduceDiscussionUi
        ? DiscussionUi.reduceDiscussionUi(biggyDiscussionUi, payload)
        : payload;
    paintBiggyDiscussion(view, { reveal });
    return view;
  }

  function rebindWorkspaceDiscussionForSelection() {
    const sid = parentBiggyConversationSessionId();
    if (!sid) return;
    dispatchBiggyDiscussion({
      type: "bind_scope",
      scopeKey: workspaceDiscussionScopeKey(),
      conversationSessionId: sid,
    });
  }

  function workspaceScopeStillMatches(epoch, fingerprint) {
    const current = currentWorkspaceTaskOrNull();
    if ((Number(ideaUi.uiGeneration) || 0) !== epoch) return false;
    if (fingerprint?.taskSources !== undefined) {
      try { if(JSON.stringify(captureTaskSourcesContext())!==fingerprint.taskSources) return false; }
      catch (_) { return false; }
    }
    if (fingerprint?.id) {
      return !!(current && current.id === fingerprint.id && current.revision === fingerprint.revision);
    }
    return !current;
  }

  const workspaceSubmissionVersions = new WeakMap();
  const workspaceSubmissionTickets = new WeakMap();
  function captureWorkspaceSubmission(input, requestId, sessionId, question) {
    if(!input || typeof input.addEventListener!=='function'
        || String(input.value || '').trim()!==question) return null;
    if(!workspaceSubmissionVersions.has(input)) {
      workspaceSubmissionVersions.set(input,0);
      input.addEventListener('input',()=>workspaceSubmissionVersions.set(input,workspaceSubmissionVersions.get(input)+1));
    }
    const ticket={input,value:input.value,version:workspaceSubmissionVersions.get(input),requestId,sessionId};
    workspaceSubmissionTickets.set(input,ticket);
    return ticket;
  }
  function clearAcceptedWorkspaceSubmission(ticket, receipt) {
    if(!ticket || workspaceSubmissionTickets.get(ticket.input)!==ticket
        || parentBiggyConversationSessionId()!==ticket.sessionId
        || receipt?.submission_accepted!==true || receipt.request_id!==ticket.requestId
        || receipt.session_id!==ticket.sessionId || ticket.input.value!==ticket.value
        || workspaceSubmissionVersions.get(ticket.input)!==ticket.version) return false;
    ticket.input.value='';
    if(typeof ticket.input.dispatchEvent==='function' && typeof Event==='function') ticket.input.dispatchEvent(new Event('input',{bubbles:true}));
    return true;
  }

  function showWorkspaceAskError(message) {
    showError(message);
    let inline = document.getElementById('workspace-ask-error');
    if (!inline) {
      inline = document.createElement('div');
      inline.id = 'workspace-ask-error';
      inline.setAttribute('role', 'alert');
      inline.style.cssText = 'color:#f87171;padding:6px 0;white-space:pre-wrap';
      document.getElementById('command-form')?.after(inline);
    }
    inline.hidden = !message;
    inline.textContent = message || '';
  }

  let workspaceAskPreparing = false;
  async function runTopChiefAsk(prompt, options = {}) {
    if (workspaceAskPreparing || ideaUi.topChiefBusy || ideaUi.outboxBusy) return;
    const question = String(prompt || '').trim();
    const input = document.getElementById(options.followup ? 'chief-top-followup' : 'command-input');
    const draft = input?.value;
    const epoch = Number(ideaUi.uiGeneration) || 0;
    const scope = workspaceDiscussionScopeKey();
    let sourceFingerprint;
    try { sourceFingerprint = JSON.stringify(captureTaskSourcesContext()); }
    catch (err) { showWorkspaceAskError(err?.message || String(err)); return; }
    if (!question || question.length > (options.followup ? 2000 : 400)) {
      showWorkspaceAskError('Enter a question within the input limit.'); return;
    }
    workspaceAskPreparing = true;
    const button = document.getElementById('ai-command-btn');
    if (button) button.disabled = true;
    showWorkspaceAskError('');
    try {
      if (!parentBiggyConversationSessionId()) {
        if (!EMBED_ROOT || typeof window.parent.biggyPrepareWorkspaceParent !== 'function')
          throw new Error('Biggy conversation preparation is unavailable. Your draft is retained.');
        await window.parent.biggyPrepareWorkspaceParent();
      }
      if (!window.frameElement?.isConnected || !window.frameElement.getBoundingClientRect().width || epoch !== (Number(ideaUi.uiGeneration) || 0)
          || scope !== workspaceDiscussionScopeKey() || input?.value !== draft
          || sourceFingerprint !== JSON.stringify(captureTaskSourcesContext()))
        throw new Error('Workspace or your draft changed while preparing. Review your question and Ask again. Nothing was sent.');
      return await runPreparedTopChiefAsk(question, options);
    } catch (err) {
      showWorkspaceAskError(err?.message || String(err));
    } finally {
      workspaceAskPreparing = false;
      if (button) button.disabled = !!(ideaUi.topChiefBusy || ideaUi.outboxBusy);
    }
  }

  async function runPreparedTopChiefAsk(prompt, options = {}) {
    const question=String(prompt||"").trim();
    const maxChars=options.followup ? 2000 : 400;
    if(!question || question.length>maxChars) { showWorkspaceAskError(`Enter a question of up to ${maxChars} characters.`); return; }
    if(ideaUi.topChiefBusy || ideaUi.outboxBusy) return;
    if(!EMBED_ROOT || typeof window.parent.biggyWorkspaceDiscuss!=="function") {
      showWorkspaceAskError("Open Workspace in Biggy to ask the current Biggy conversation. Your draft is retained."); return;
    }
    const selected=currentWorkspaceTaskOrNull();
    let taskSourcesContext;
    try { taskSourcesContext=captureTaskSourcesContext(); }
    catch(err) { showWorkspaceAskError(err?.message || String(err));return; }
    const fingerprint={id:selected?.id || null,revision:selected?.revision || null,taskSources:JSON.stringify(taskSourcesContext)};
    const epoch=Number(ideaUi.uiGeneration)||0;
    const button=document.getElementById("ai-command-btn");
    const askScopeKey = workspaceDiscussionScopeKey();
    const sessionGate =
      DiscussionCaller && DiscussionCaller.gateConversationSession
        ? DiscussionCaller.gateConversationSession(
            parentBiggyConversationSessionId,
            window.parent,
            "Choose an idle Biggy conversation in the sidebar, then return to Workspace.",
          )
        : {
            ok: !!parentBiggyConversationSessionId(),
            conversationSessionId: parentBiggyConversationSessionId(),
            error:
              "Choose an idle Biggy conversation in the sidebar, then return to Workspace.",
          };
    if (!sessionGate.ok) {
      showWorkspaceAskError(sessionGate.error || sessionGate.message || "No Biggy conversation selected.");
      return;
    }
    const conversationSessionId = sessionGate.conversationSessionId;
    const submissionId=crypto.randomUUID();
    const submissionTicket=captureWorkspaceSubmission(document.getElementById(options.followup?'chief-top-followup':'command-input'),submissionId,conversationSessionId,question);
    ideaUi.topChiefBusy=true;if(button)button.disabled=true;
    showWorkspaceAskError("");
    dispatchBiggyDiscussion({
      type: "ask_start",
      scopeKey: askScopeKey,
      question,
      conversationSessionId,
      captureUiEpoch: epoch,
    });
    try {
      let fresh=selected;
      if(selected){
        const rows=await api("/api/v1/tasks");
        fresh=(rows.tasks||[]).find(row=>row.id===fingerprint.id);
        if(!fresh || fresh.revision!==fingerprint.revision) throw new Error("This item changed. Refresh it and review your question before sending.");
      }
      const current=currentWorkspaceTaskOrNull();
      if(parentBiggyConversationSessionId()!==conversationSessionId || !workspaceScopeStillMatches(epoch, fingerprint)) {
        dispatchBiggyDiscussion(
          DiscussionCaller && DiscussionCaller.scopeAbortDispatch
            ? DiscussionCaller.scopeAbortDispatch(
                parentBiggyConversationSessionId,
                window.parent,
                workspaceDiscussionScopeKey,
                question,
                epoch,
              )
            : {
                type: "ask_scope_abort",
                scopeKey: workspaceDiscussionScopeKey(),
                question,
                conversationSessionId: parentBiggyConversationSessionId(),
                captureUiEpoch: epoch,
              },
        );
        return;
      }
      const recordSnapshot=fresh ? {task_id:fresh.id,revision:fresh.revision,title:fresh.title||"",notes:fresh.notes||"",provenance:fresh.provenance||""}
        : {task_id:"workspace_general",revision:0,title:"General Workspace discussion",notes:"",provenance:"owner"};
      const snapshot=Object.freeze({...recordSnapshot,module_context:taskSourcesDiscussionModuleContext(),task_sources_context:taskSourcesContext});
      const result=await window.parent.biggyWorkspaceDiscuss(question,snapshot,submissionId,{
        onAccepted: receipt => {
          if (parentBiggyConversationSessionId()===conversationSessionId && workspaceScopeStillMatches(epoch,fingerprint))
            clearAcceptedWorkspaceSubmission(submissionTicket,receipt);
        },
      });
      if (
        result.current_scope === false ||
        parentBiggyConversationSessionId()!==conversationSessionId ||
        !workspaceScopeStillMatches(epoch, fingerprint) ||
        (result.session_id && result.session_id !== conversationSessionId)
      ) {
        dispatchBiggyDiscussion(
          DiscussionCaller && DiscussionCaller.scopeAbortDispatch
            ? DiscussionCaller.scopeAbortDispatch(
                parentBiggyConversationSessionId,
                window.parent,
                workspaceDiscussionScopeKey,
                question,
                epoch,
              )
            : {
                type: "ask_scope_abort",
                scopeKey: workspaceDiscussionScopeKey(),
                question,
                conversationSessionId: parentBiggyConversationSessionId(),
                captureUiEpoch: epoch,
              },
        );
        return;
      }
      clearAcceptedWorkspaceSubmission(submissionTicket,result);
      if(result?.read_terminal===true) {
        dispatchBiggyDiscussion({type:'ask_error',terminalOutcome:true,scopeKey:askScopeKey,question,
          message:result.message,conversationSessionId,captureUiEpoch:epoch});
        return result;
      }
      if(result?.pending===true) {
        dispatchBiggyDiscussion({type:'ask_pending',scopeKey:askScopeKey,question,requestId:result.request_id,
          message:result.progress,conversationSessionId,captureUiEpoch:epoch});
        return result;
      }
      const laneText = DiscussionPanel && DiscussionPanel.discussionLaneLabel
        ? DiscussionPanel.discussionLaneLabel(result)
        : (result.backend === "gpt"
          ? "Biggy · GPT — also saved in the current Biggy conversation."
          : (result.timing?.fallback_reason
            ? "Biggy · Local fallback — also saved in the current Biggy conversation."
            : "Biggy · Local — also saved in the current Biggy conversation."));
      dispatchBiggyDiscussion({
        type: "ask_success",
        requestId: result.request_id,
        scopeKey: askScopeKey,
        question,
        reply: result.reply,
        laneText,
        timing: result.timing,
        conversationSessionId,
        captureUiEpoch: epoch,
      });
      return result;
    } catch(err){
      if(parentBiggyConversationSessionId()!==conversationSessionId || !workspaceScopeStillMatches(epoch,fingerprint)) {
        dispatchBiggyDiscussion({type:'bind_scope'});return;
      }
      const msg=err?.message||String(err);
      showWorkspaceAskError(msg);
      dispatchBiggyDiscussion({
        type: "ask_error",
        scopeKey: askScopeKey,
        question,
        message: msg,
        conversationSessionId,
        captureUiEpoch: epoch,
      });
    }
    finally{ideaUi.topChiefBusy=false;if(button)button.disabled=false;}
  }


  async function refreshBiggyDiscussion() {
    if(!EMBED_ROOT || typeof window.parent.biggyWorkspaceRefreshDiscussion!=="function") {showError("Open Workspace in Biggy to refresh its conversation.");return;}
    const refreshScopeKey = workspaceDiscussionScopeKey();
    const refreshSessionGate =
      DiscussionCaller && DiscussionCaller.gateConversationSession
        ? DiscussionCaller.gateConversationSession(
            parentBiggyConversationSessionId,
            window.parent,
            "Choose a Biggy conversation before refreshing discussion.",
          )
        : {
            ok: !!parentBiggyConversationSessionId(),
            conversationSessionId: parentBiggyConversationSessionId(),
            error: "Choose a Biggy conversation before refreshing discussion.",
          };
    if (!refreshSessionGate.ok) {
      showError(refreshSessionGate.error || "Choose a Biggy conversation before refreshing discussion.");
      return;
    }
    const conversationSessionId = refreshSessionGate.conversationSessionId;
    const refreshEpoch = Number(ideaUi.uiGeneration) || 0;
    let refreshFingerprint;
    try {
      const selected=currentWorkspaceTaskOrNull();
      refreshFingerprint={id:selected?.id || null,revision:selected?.revision || null,taskSources:JSON.stringify(captureTaskSourcesContext())};
    } catch(err) {showError(err?.message || String(err));return;}
    const refreshScopeCurrent=()=>parentBiggyConversationSessionId()===conversationSessionId && workspaceScopeStillMatches(refreshEpoch,refreshFingerprint);
    dispatchBiggyDiscussion({
      type: "refresh_start",
      scopeKey: refreshScopeKey,
      conversationSessionId,
      captureUiEpoch: refreshEpoch,
    });
    try {
      const result=await window.parent.biggyWorkspaceRefreshDiscussion(taskSourcesDiscussionModuleContext());
      if(!refreshScopeCurrent()) {dispatchBiggyDiscussion({type:'bind_scope'});return;}
      if (result && result.status === "no_record") {
        dispatchBiggyDiscussion({
          type: "refresh_error",
          scopeKey: refreshScopeKey,
          message: String(
            result.reply || "No retained Biggy Workspace discussion for this conversation.",
          ),
          conversationSessionId,
          captureUiEpoch: refreshEpoch,
        });
        return;
      }
      if(result?.pending===true) {
        dispatchBiggyDiscussion({type:'refresh_pending',scopeKey:refreshScopeKey,requestId:result.request_id,
          resultScopeKey:workspaceDiscussionScopeFromSnapshot(result.workspace_snapshot),
          resultSessionId:result.session_id,question:result.question,message:result.progress,
          conversationSessionId,captureUiEpoch:refreshEpoch});
        return;
      }
      const laneText = DiscussionPanel && DiscussionPanel.refreshLaneLabel
        ? DiscussionPanel.refreshLaneLabel(result)
        : ((result.backend === "gpt" ? "Biggy · GPT" : (result.backend ? "Biggy · " + result.backend : "Biggy · governed reply")) + " — retained reply; nothing resent.");
      const scopeFromSnapshot = workspaceDiscussionScopeFromSnapshot;
      const refreshDispatch =
        DiscussionCaller &&
        DiscussionCaller.buildRefreshDispatch &&
        DiscussionEmbed &&
        DiscussionEmbed.validateRefreshResult
          ? DiscussionCaller.buildRefreshDispatch(
              DiscussionEmbed.validateRefreshResult,
              scopeFromSnapshot,
              {
                refreshScopeKey,
                conversationSessionId,
                result,
                laneText,
              },
            )
          : {
              type: "refresh_success",
              scopeKey: refreshScopeKey,
              resultScopeKey:
                scopeFromSnapshot && result.workspace_snapshot
                  ? scopeFromSnapshot(result.workspace_snapshot)
                  : refreshScopeKey,
              resultSessionId: result.session_id,
              question: String(result.question || ""),
              reply: result.reply,
              laneText,
              timing: result.timing,
              conversationSessionId,
              captureUiEpoch: refreshEpoch,
            };
      if (refreshDispatch && refreshDispatch.captureUiEpoch === undefined) {
        refreshDispatch.captureUiEpoch = refreshEpoch;
      }
      if (refreshDispatch) refreshDispatch.requestId = result.request_id;
      dispatchBiggyDiscussion(refreshDispatch);
    } catch(err){
      if(!refreshScopeCurrent()) {dispatchBiggyDiscussion({type:'bind_scope'});return;}
      const msg=err?.message||String(err);
      showError(msg);
      dispatchBiggyDiscussion({
        type: "refresh_error",
        scopeKey: refreshScopeKey,
        message: msg,
        conversationSessionId,
        captureUiEpoch: refreshEpoch,
      });
    }
  }

  async function queueTopChiefFollowUp() {
    const input=document.getElementById("chief-top-followup");
    await runTopChiefAsk(input?.value||"",{followup:true});
    // New Biggy discussion uses current item/context; no Chief request is retargeted.
  }

  async function copyTopChiefConversation() {
    const status = document.getElementById("chief-top-status");
    const text = ideaUi.topConversationCopy || "";
    if (!text) {
      if (status) status.textContent = "Refresh conversation before copying.";
      return;
    }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        if (status) status.textContent = "Conversation copied (plain text).";
        return;
      }
    } catch (_err) {}
    const pre = document.getElementById("chief-top-conversation");
    if (pre) {
      const range = document.createRange();
      range.selectNodeContents(pre);
      const sel = window.getSelection();
      if (sel) { sel.removeAllRanges(); sel.addRange(range); }
    }
    if (status) status.textContent = "Clipboard unavailable — select text and copy manually.";
  }

  function refreshDecisionPreview() {
    if (!ideaDecision) return;
    ideaDecision.review();
  }

  function openIdeaDecision(task) {
    if (!ideaDecision) return;
    const opened = ideaDecision.open(task);
    if (!opened || !opened.ok) return;
    const conclusion = document.getElementById("idea-decision-conclusion");
    if (conclusion) conclusion.focus({ preventScroll: true });
  }

  function closeIdeaDecision() {
    if (!ideaDecision) {
      const dialog = document.getElementById("idea-decision-dialog");
      if (dialog) dialog.hidden = true;
      return;
    }
    ideaDecision.close();
  }

  async function confirmIdeaDecision() {
    if (!ideaDecision) return;
    await ideaDecision.confirm();
  }

  function setAiAnswerPanel({ loading, text, meta, showRetry }) {
    const panel = document.getElementById("ai-answer-panel");
    const loadingEl = document.getElementById("ai-loading");
    const answerEl = document.getElementById("ai-answer");
    const metaEl = document.getElementById("ai-answer-meta");
    const retryBtn = document.getElementById("ai-retry");
    if (!panel || !loadingEl || !answerEl || !metaEl || !retryBtn) return;
    panel.hidden = false;
    loadingEl.hidden = !loading;
    retryBtn.hidden = !showRetry;
    // textContent only — never assign model output via innerHTML.
    answerEl.textContent = text || "";
    metaEl.textContent = meta || "";
  }

  // —— Mail, phone and HAL dashboards (Biggy-mediated) ——
  // Mail is read-only through Biggy; replies are local drafts; mail-to-task is an
  // owner-reviewed proposal written only to Workspace. The only Biggy write is the
  // owner's explicit phone Reconnect through the existing adapter.
  const PaPanels = window.BiggyPaPanels || null;
  const localStore = (() => {
    try {
      return window.localStorage;
    } catch (_err) {
      return null;
    }
  })();
  const mailState = { query: "", list: null, fetchedAt: 0, loading: false, rev: 0, selected: null, thread: null, threadRev: 0, profile: "" };
  const halState = { entries: null, loading: false, fetchedAt: 0 };

  function mkEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = String(text);
    return node;
  }

  let librarySearchReturn = null;

  function openLibrarySearch() {
    const dialog = document.getElementById("library-search-dialog");
    const trigger = document.getElementById("open-library-search");
    const input = document.getElementById("rag-input");
    if (!dialog) return;
    const active = document.activeElement;
    if (trigger && active instanceof HTMLElement && (active === trigger || trigger.contains(active))) {
      librarySearchReturn = trigger;
    } else if (active instanceof HTMLElement && document.contains(active)) {
      librarySearchReturn = active;
    } else if (trigger) {
      librarySearchReturn = trigger;
    } else {
      librarySearchReturn = null;
    }
    dialog.hidden = false;
    if (input && !input.disabled) input.focus({ preventScroll: true });
    else {
      const closeBtn = document.getElementById("close-library-search");
      if (closeBtn) closeBtn.focus({ preventScroll: true });
    }
  }

  function closeLibrarySearch() {
    const dialog = document.getElementById("library-search-dialog");
    if (dialog) dialog.hidden = true;
    const target = librarySearchReturn;
    librarySearchReturn = null;
    if (target instanceof HTMLElement && document.contains(target)) {
      target.focus({ preventScroll: true });
    }
  }

  function openMail() {
    if (!EMBED_ROOT || !PaPanels) return;
    document.getElementById("mail-dialog").hidden = false;
    document.getElementById("mail-query").focus({ preventScroll: true });
    if (!mailState.fetchedAt || PaPanels.freshness(mailState.fetchedAt, Date.now()) === "stale") loadMail(mailState.query);
    else renderMail();
  }

  function closeMail() {
    document.getElementById("mail-dialog").hidden = true;
    restoreToolbarFocus();
  }

  async function loadMail(query) {
    if (!EMBED_ROOT || !PaPanels) return;
    mailState.query = String(query || "").trim();
    mailState.loading = true;
    const rev = ++mailState.rev;
    renderMail();
    const res = await biggyGet(PaPanels.listUrl(mailState.query), 30000);
    if (rev !== mailState.rev) return;
    mailState.loading = false;
    mailState.list = PaPanels.classifyList(res.status, res.body, res.error, mailState.query);
    mailState.fetchedAt = Date.now();
    mailState.profile = String((res.body && res.body.profile) || mailState.profile || "");
    if (mailState.selected && !mailState.list.rows.some((r) => r.id === mailState.selected.id)) {
      mailState.selected = null;
      mailState.thread = null;
    }
    if (!mailState.query && TodaySources && res.body && res.body.schema === "biggy.pa.mail.v2") {
      todayState.mail = TodaySources.classifyMail(res.status, res.body, res.error);
      todayState.mail.checkedAt = mailState.fetchedAt;
      renderReadiness();
    }
    renderMail();
  }

  function renderMail() {
    const status = document.getElementById("mail-status");
    const source = document.getElementById("mail-source");
    const list = document.getElementById("mail-list");
    if (!status || !list) return;
    const view = mailState.list;
    if (mailState.loading) {
      status.className = "mail-status state-loading";
      status.textContent = mailState.query ? `Searching “${mailState.query}” through Biggy…` : "Loading inbox through Biggy…";
    } else if (!view) {
      status.className = "mail-status state-idle";
      status.textContent = "Not loaded yet.";
    } else {
      const projected = PaPanels.projectCollectionAge
        ? PaPanels.projectCollectionAge(view, Date.now(), mailState.fetchedAt)
        : view;
      const state = projected.state;
      status.className = `mail-status state-${state}`;
      status.textContent = `${state === "stale" ? "(stale — Refresh) " : ""}${view.message} · fetched ${clockNow(mailState.fetchedAt)}`;
    }
    if (source) source.textContent = view ? view.source : "Biggy Gmail";
    list.innerHTML = "";
    list.classList.toggle("is-loading", mailState.loading);
    for (const row of (view && view.rows) || []) {
      const li = mkEl("li", `mail-row${row.unread ? " unread" : ""}${mailState.selected && mailState.selected.id === row.id ? " selected" : ""}`);
      li.tabIndex = 0;
      li.setAttribute("role", "button");
      const top = mkEl("div", "mail-row-top");
      top.append(mkEl("strong", "", row.fromName || row.fromAddress || "(unknown sender)"), mkEl("span", "meta", row.date.replace(/\s*[+-]\d{4}.*$/, "")));
      li.append(top, mkEl("div", "mail-subject", row.subject), mkEl("div", "meta mail-snippet", row.snippet));
      if (PaPanels.loadDraft(localStore, PaPanels.draftKey(row))) li.appendChild(mkEl("span", "mail-badge", "local draft"));
      li.addEventListener("click", () => selectMail(row));
      li.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          selectMail(row);
        }
      });
      list.appendChild(li);
    }
    renderThread();
  }

  async function selectMail(row) {
    mailState.selected = row;
    const rev = ++mailState.threadRev;
    const url = PaPanels.threadUrl(row.threadId);
    mailState.thread = url
      ? { state: "loading", message: "Reading thread through Biggy…", messages: [] }
      : PaPanels.classifyThread(404, null, null);
    renderMail();
    if (!url) return;
    const res = await biggyGet(url, 30000);
    if (rev !== mailState.threadRev) return;
    mailState.thread = PaPanels.classifyThread(res.status, res.body, res.error);
    renderThread();
  }

  function renderThread() {
    const root = document.getElementById("mail-thread");
    if (!root) return;
    root.innerHTML = "";
    const row = mailState.selected;
    if (!row) {
      root.appendChild(mkEl("p", "meta", "Select a message to read it. Reading here does not mark it read."));
      return;
    }
    const head = mkEl("header", "mail-thread-head");
    head.appendChild(mkEl("h3", "", row.subject));
    const link = PaPanels.gmailLink(row.threadId);
    if (link) {
      const a = mkEl("a", "small-link", "Open in Gmail ↗");
      a.href = link;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.title = "Opens in the Gmail account signed in to this browser";
      head.appendChild(a);
    }
    root.appendChild(head);
    const thread = mailState.thread || { state: "loading", message: "", messages: [] };
    root.appendChild(mkEl("p", `meta state-${thread.state}`, thread.message));
    const messages = thread.state === "ready" ? thread.messages : [];
    if (messages.length) {
      for (const m of messages) {
        const art = mkEl("article", `mail-message${m.unread ? " unread" : ""}`);
        art.appendChild(mkEl("div", "mail-message-meta", `${m.from}${m.date ? ` · ${m.date}` : ""}`));
        if (m.to) art.appendChild(mkEl("div", "meta", `To: ${m.to}${m.cc ? ` · Cc: ${m.cc}` : ""}`));
        art.appendChild(mkEl("pre", "mail-message-body", m.body || m.snippet || "(no text body)"));
        if (m.bodyTruncated) art.appendChild(mkEl("p", "meta", "Long message shortened; open in Gmail for the rest."));
        root.appendChild(art);
      }
    } else if (thread.state !== "loading") {
      const art = mkEl("article", "mail-message");
      art.appendChild(mkEl("div", "mail-message-meta", `${row.from}${row.date ? ` · ${row.date}` : ""}`));
      art.appendChild(mkEl("pre", "mail-message-body", row.snippet ? `Preview snippet: ${row.snippet}` : "(no preview)"));
      root.appendChild(art);
    }
    const latest = messages.length ? messages[messages.length - 1] : row;
    root.appendChild(renderReplyDraft(row, latest));
    root.appendChild(renderTaskProposal(latest));
  }

  function renderReplyDraft(row, latest) {
    const key = PaPanels.draftKey(row);
    const saved = PaPanels.loadDraft(localStore, key);
    const box = mkEl("section", "mail-draft");
    box.appendChild(mkEl("h4", "", "Reply draft — local only"));
    const to = mkEl("input");
    to.type = "text";
    to.maxLength = 1000;
    to.setAttribute("aria-label", "Draft recipient");
    to.value = saved ? saved.to : latest.fromAddress || latest.from || "";
    const subject = mkEl("input");
    subject.type = "text";
    subject.maxLength = 300;
    subject.setAttribute("aria-label", "Draft subject");
    subject.value = saved ? saved.subject : PaPanels.replySubject(row.subject);
    const body = mkEl("textarea");
    body.rows = 5;
    body.maxLength = 20000;
    body.setAttribute("aria-label", "Draft text");
    body.placeholder = "Write a reply. It stays on this device until you send it yourself from Gmail.";
    body.value = saved ? saved.body : "";
    const note = mkEl("p", "meta", saved ? `Saved on this device ${clockNow(saved.savedAt)} · not sent · not in Gmail` : "Not saved · not sent · not in Gmail");
    const actions = mkEl("div", "row");
    const save = mkEl("button", "small", "Save draft on this device");
    save.type = "button";
    const copy = mkEl("button", "secondary small", "Copy draft text");
    copy.type = "button";
    const discard = mkEl("button", "secondary small", "Discard local draft");
    discard.type = "button";
    discard.disabled = !saved;
    const saveLocal = () => {
      const entry = PaPanels.saveDraft(localStore, key, { to: to.value, subject: subject.value, body: body.value, sourceMessageId: latest.id }, Date.now());
      note.textContent = entry ? `Saved on this device ${clockNow(entry.savedAt)} · not sent · not in Gmail` : "Could not save: this browser blocks local storage.";
      discard.disabled = !entry;
      renderMailListBadges();
    };
    save.addEventListener("click", saveLocal);
    let autosave = null;
    for (const field of [to, subject, body]) {
      field.addEventListener("input", () => {
        clearTimeout(autosave);
        if (body.value.trim()) autosave = setTimeout(saveLocal, 800);
        else note.textContent = "Not saved · not sent · not in Gmail";
      });
    }
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(PaPanels.draftText({ to: to.value, subject: subject.value, body: body.value }));
        note.textContent = "Draft text copied — paste it into Gmail to send it yourself.";
      } catch (_err) {
        note.textContent = "Copy was blocked by the browser; select the text and copy it manually.";
      }
    });
    discard.addEventListener("click", () => {
      clearTimeout(autosave);
      autosave = null;
      if (!PaPanels.deleteDraft(localStore, key)) {
        note.textContent = "Could not discard the draft on this device. Your text is still here.";
        return;
      }
      to.value = latest.fromAddress || latest.from || "";
      subject.value = PaPanels.replySubject(row.subject);
      body.value = "";
      discard.disabled = true;
      note.textContent = "Local draft discarded.";
      renderMailListBadges();
    });
    actions.append(save, copy, discard);
    box.append(to, subject, body, actions, note);
    return box;
  }

  function renderMailListBadges() {
    const rows = (mailState.list && mailState.list.rows) || [];
    document.querySelectorAll("#mail-list .mail-row").forEach((li, i) => {
      const row = rows[i];
      const has = row && PaPanels.loadDraft(localStore, PaPanels.draftKey(row));
      const badge = li.querySelector(".mail-badge");
      if (has && !badge) li.appendChild(mkEl("span", "mail-badge", "local draft"));
      if (!has && badge) badge.remove();
    });
  }

  function renderTaskProposal(message) {
    const box = mkEl("section", "mail-proposal");
    box.appendChild(mkEl("h4", "", "Task from this email"));
    const status = mkEl("p", "meta", "Review a proposed Workspace task before anything is created.");
    const start = mkEl("button", "secondary small", "Propose task…");
    start.type = "button";
    start.addEventListener("click", async () => {
      start.disabled = true;
      status.textContent = "Checking Workspace for an existing task from this email…";
      let tasks = [];
      try {
        tasks = (await api("/api/v1/tasks")).tasks || [];
      } catch (err) {
        status.textContent = `Could not check existing tasks: ${err.message}. Nothing was created.`;
        start.disabled = false;
        return;
      }
      const existing = PaPanels.findExistingTask(tasks, message.id);
      if (existing) {
        status.textContent = `Already a Workspace task: “${existing.title}” (${existing.status}). Not proposing a duplicate.`;
        return;
      }
      start.remove();
      status.textContent = "No Workspace task from this email yet. Review, then create — nothing is saved until you do.";
      box.appendChild(renderProposalForm(PaPanels.taskProposal(message, mailState.profile), status));
    });
    const record = message.id && PaPanels.proposalRecord(localStore, message.id);
    if (record) status.textContent = `A Workspace task was created from this email on this device (${clockNow(record.createdAt)}).`;
    box.append(status, start);
    return box;
  }

  function renderProposalForm(proposal, status) {
    const form = mkEl("form", "compact-form mail-proposal-form");
    const title = mkEl("input");
    title.name = "title";
    title.required = true;
    title.maxLength = 240;
    title.value = proposal.title;
    title.setAttribute("aria-label", "Task title");
    const due = mkEl("input");
    due.type = "date";
    due.name = "due_on";
    due.setAttribute("aria-label", "Due date (optional)");
    const priority = mkEl("select");
    priority.name = "priority";
    for (const v of ["normal", "high", "low"]) {
      const o = mkEl("option", "", v);
      o.value = v;
      priority.appendChild(o);
    }
    const notes = mkEl("pre", "mail-proposal-notes", proposal.notes);
    const create = mkEl("button", "small", "Create Workspace task");
    create.type = "submit";
    const cancel = mkEl("button", "secondary small", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => {
      form.remove();
      status.textContent = "Proposal dismissed. Nothing was created.";
    });
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      create.disabled = true;
      const body = { title: title.value.trim(), priority: priority.value, notes: proposal.notes };
      body.mail_source = {profile: mailState.profile || "biggy", message_id: proposal.messageId};
      if (due.value) body.due_on = due.value;
      try {
        const res = await api("/api/v1/tasks", { method: "POST", body: JSON.stringify(body) });
        PaPanels.rememberProposal(localStore, proposal.messageId, res.task && res.task.id, Date.now());
        form.remove();
        status.textContent = `Created Workspace task “${body.title}”. The email itself was not changed.`;
        try {
          await refresh();
        } catch (err) {
          status.textContent = `Created Workspace task “${body.title}”. Planner refresh failed: ${err.message}. Reload to see the task. The email itself was not changed.`;
        }
      } catch (err) {
        create.disabled = false;
        status.textContent = err.uncertain ? err.message : `Task not created: ${err.message}`;
      }
    });
    const row = mkEl("div", "row");
    row.append(due, priority);
    const actions = mkEl("div", "row");
    actions.append(create, cancel);
    form.append(title, row, mkEl("p", "meta", "Notes keep the email's source identity:"), notes, actions);
    return form;
  }

  // —— Phone ——

  async function reconnectPhone() {
    if (!EMBED_ROOT || !TodaySources || !PaPanels) return;
    todayState.phone = { state: "loading", message: "Reconnecting through Biggy's existing adapter…" };
    renderReadiness();
    renderPhone();
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), 45000) : null;
    let res;
    try {
      const r = await fetch(PaPanels.routes.PHONE_ROUTE, {
        method: "POST",
        credentials: "same-origin",
        headers: { Accept: "application/json", "Content-Type": "application/json" },
        body: JSON.stringify({ action: "reconnect" }),
        signal: ctrl ? ctrl.signal : undefined,
      });
      res = { status: r.status, body: await r.json().catch(() => null), error: null };
    } catch (err) {
      res = { status: 0, body: null, error: err && err.name === "AbortError" ? "timed out" : (err && err.message) || String(err) };
    } finally {
      if (timer) clearTimeout(timer);
    }
    todayState.phone = TodaySources.classifyPhone(res.status, res.body, res.error);
    todayState.phone.checkedAt = Date.now();
    renderReadiness();
    renderPhone();
  }

  function renderPhone() {
    const status = document.getElementById("phone-status");
    const last = document.getElementById("phone-last-ok");
    if (!status || !PaPanels) return;
    const row = todayState.phone;
    if (row.state === "idle") {
      const prior = PaPanels.phoneView({ state: "idle" }, localStore, Date.now());
      status.className = "phone-status state-idle";
      status.textContent = EMBED_ROOT ? "Not checked yet." : "Phone status comes from Biggy; open Workspace inside Biggy.";
      if (last) last.textContent = prior.lastOkAt ? `Last successful check ${new Date(prior.lastOkAt).toLocaleString()}` : "";
      return;
    }
    const view = PaPanels.phoneView(row, localStore, row.checkedAt || Date.now());
    const projected = TodaySources && TodaySources.projectCollectionAge
      ? TodaySources.projectCollectionAge(row, Date.now())
      : row;
    const displayState = projected.state || row.state;
    status.className = `phone-status state-${displayState === "ready" ? "ready" : displayState === "stale" ? "stale" : displayState === "loading" ? "loading" : displayState === "error" ? "error" : "not_ready"}`;
    status.textContent = `${displayState === "stale" ? "(stale) " : ""}${view.label}${view.detail ? ` — ${view.detail}` : ""}${row.checkedAt ? ` · checked ${clockNow(row.checkedAt)}` : ""}`;
    if (last) last.textContent = view.lastOkAt ? `Last successful check ${new Date(view.lastOkAt).toLocaleString()}` : "No successful check recorded on this device.";
    const reconnect = document.getElementById("reconnect-phone");
    if (reconnect && EMBED_ROOT) reconnect.disabled = !view.canReconnect;
  }

  function openPhoneControls() {
    if (!EMBED_ROOT || !PaPanels) return;
    const frame = document.getElementById("phone-frame");
    frame.src = PaPanels.routes.PHONE_INTERFACE;
    document.getElementById("phone-dialog").hidden = false;
    document.getElementById("close-phone").focus({ preventScroll: true });
  }

  function closePhoneControls() {
    const frame = document.getElementById("phone-frame");
    if (frame) frame.src = "about:blank";
    document.getElementById("phone-dialog").hidden = true;
    restoreToolbarFocus();
  }

  // —— HAL dashboards ——

  async function refreshHalDashboards() {
    if (!EMBED_ROOT || !PaPanels) return;
    halState.loading = true;
    renderHalDashboards();
    const res = await biggyGet(PaPanels.routes.HAL_ROUTE, 20000);
    halState.loading = false;
    halState.fetchedAt = Date.now();
    halState.entries = PaPanels.summarizeHal(res.status, res.body, res.error, halState.fetchedAt);
    renderHalDashboards();
  }

  function renderHalDashboards() {
    const list = document.getElementById("hal-dash-list");
    if (!list || !PaPanels) return;
    if (!EMBED_ROOT) return;
    list.innerHTML = "";
    const entries = halState.entries || PaPanels.summarizeHal(0, null, "not loaded", Date.now());
    for (const entry of entries) {
      const li = mkEl("li", `hal-dash-entry state-${halState.loading ? "loading" : entry.state}`);
      const text = mkEl("div", "hal-dash-text");
      text.appendChild(mkEl("strong", "", entry.name));
      text.appendChild(mkEl("span", "meta", halState.loading ? "Loading…" : entry.line));
      if (entry.updatedMs) {
        const mins = Math.max(0, Math.round((Date.now() - entry.updatedMs) / 60000));
        text.appendChild(mkEl("span", "meta", `${entry.state === "stale" ? "stale · " : ""}HAL updated ${mins < 90 ? `${mins} min` : `${Math.round(mins / 60)} h`} ago`));
      }
      const open = mkEl("button", "secondary small", "Open");
      open.type = "button";
      open.title = `Open HAL Secondary Glass (${entry.name} tile)`;
      open.addEventListener("click", () => openHalEntry(entry.name));
      li.append(text, open);
      list.appendChild(li);
    }
  }

  function openHalEntry(name) {
    const meta = document.getElementById("hal-glass-dialog-meta");
    if (meta) meta.textContent = `${name ? `${name} tile · ` : ""}Rendered by HAL · check each tile's own update time`;
    openHalGlass();
  }

  async function runAiAssist(prompt) {
    // Retained callers use the same Workspace admission, never the legacy local infer command.
    return runTopChiefAsk(prompt, {followup:true});
  }

  function ragQualityLabel(state) {
    const raw = String(state == null ? "" : state).trim();
    if (!raw) return "quality unknown";
    const s = raw.toLowerCase().replace(/[\s-]+/g, "_");
    if (s === "verified") return "verified";
    if (s === "needs_review") return "needs review · unverified";
    return `${raw} · unverified`;
  }

  function safeCorpusOpenHref(url) {
    const raw = String(url == null ? "" : url).trim();
    if (!raw) return "";
    if (raw.indexOf("://") >= 0 || raw.indexOf("//") === 0 || raw.indexOf("\\") >= 0) {
      return "";
    }
    if (raw.charAt(0) !== "/") return "";
    const path = raw.split("?")[0].split("#")[0];
    const prefixes = [
      "/api/biggy/rag/doc/",
      "/api/biggy/rag/preview/",
    ];
    let ok = false;
    let rest = "";
    for (const p of prefixes) {
      if (path.indexOf(p) === 0) {
        ok = true;
        rest = path.slice(p.length);
        break;
      }
    }
    if (!ok || !rest || rest.charAt(0) === "/") return "";
    if (path.split("/").indexOf("..") >= 0) return "";
    const hashIdx = raw.indexOf("#");
    return hashIdx >= 0 ? path + raw.slice(hashIdx) : path;
  }

  function setRagPanel({ loading, answer, citations, meta, showRetry }) {
    const loadingEl = document.getElementById("rag-loading");
    const answerEl = document.getElementById("rag-answer");
    const listEl = document.getElementById("rag-citations");
    const metaEl = document.getElementById("rag-meta");
    const retryBtn = document.getElementById("rag-retry");
    if (!loadingEl || !answerEl || !listEl || !metaEl || !retryBtn) return;
    loadingEl.hidden = !loading;
    retryBtn.hidden = !showRetry;
    answerEl.hidden = !answer;
    answerEl.textContent = answer || "";
    metaEl.textContent = meta || "";
    listEl.innerHTML = "";
    const rows = Array.isArray(citations) ? citations : [];
    const clear = document.getElementById("rag-clear");
    if (clear) clear.hidden = !(loading || answer || rows.length || meta || showRetry);
    listEl.hidden = rows.length === 0;
    for (const c of rows) {
      const li = document.createElement("li");
      const page = c.page != null ? `, page ${c.page}` : "";
      const qual = document.createElement("span");
      qual.className = "rag-quality";
      qual.textContent = ragQualityLabel(c.quality_state);
      const body = document.createElement("span");
      body.textContent = `${c.source || "Source"}${page}: ${c.snippet || ""}`;
      li.appendChild(qual);
      li.appendChild(document.createTextNode(" "));
      li.appendChild(body);
      const href = safeCorpusOpenHref(c.url);
      if (href) {
        li.appendChild(document.createTextNode(" "));
        const a = document.createElement("a");
        a.className = "rag-open-source";
        a.href = href;
        a.target = "_blank";
        // noopener only — noreferrer strips Referer and breaks Hermes sidecar
        // provenance (Sec-Fetch-Site:same-origin with no Origin/Referer → 403).
        a.rel = "noopener";
        a.referrerPolicy = "same-origin";
        a.textContent = "Open source";
        li.appendChild(a);
      }
      listEl.appendChild(li);
    }
  }

  let ragSearchRevision = 0;

  const libraryModuleContext = Object.freeze({module: "library", scope_id: "library", source: "library_query", provenance: "owner_gui"});

  function paintLibraryDiscussion(result) {
    if (result?.read_terminal === true) {
      setRagPanel({loading:false, answer:"", citations:[], meta:result.message || "No verified Library answer is available.", showRetry:true});
    } else if (result?.pending === true) {
      setRagPanel({loading:false, answer:"", citations:[], meta:result.progress || "Library question is still unresolved. Refresh checks its existing request.", showRetry:true});
    } else {
      setRagPanel({loading:false, answer:typeof result?.reply === "string" ? result.reply : "", citations:[], meta:"Saved in the current Biggy conversation.", showRetry:false});
    }
  }

  async function runRagSearch(query) {
    const value = String(query || "").trim();
    if (!value || ragBusy) return;
    if (value.length > 1000) { showError("Enter a Library question of up to 1000 characters."); return; }
    if (!EMBED_ROOT || typeof window.parent.biggyWorkspaceDiscuss !== "function") {
      showError("Open Library in Biggy to ask the current conversation. Your draft is retained."); return;
    }
    const sessionId = parentBiggyConversationSessionId();
    if (!sessionId) { showError("Choose a Biggy conversation before asking Library."); return; }
    ragBusy = true;
    lastRagQuery = value;
    const revision = ++ragSearchRevision;
    const input = document.getElementById("rag-input");
    const requestId = crypto.randomUUID();
    const ticket = captureWorkspaceSubmission(input, requestId, sessionId, value);
    renderHealth();
    setRagPanel({loading:true, answer:"", citations:[], meta:"", showRetry:false});
    showError("");
    try {
      const snapshot = {task_id:"workspace_general", revision:0, title:"General Library discussion", notes:"", provenance:"owner", module_context:libraryModuleContext};
      // Common bridge owns reservation, one POST and exact-ID recovery. No direct RAG fallback.
      const result = await window.parent.biggyWorkspaceDiscuss(value, snapshot, requestId);
      if (revision !== ragSearchRevision || parentBiggyConversationSessionId() !== sessionId || result.current_scope === false) return;
      clearAcceptedWorkspaceSubmission(ticket, result);
      paintLibraryDiscussion(result);
    } catch (err) {
      if (revision !== ragSearchRevision || parentBiggyConversationSessionId() !== sessionId) return;
      setRagPanel({loading:false, answer:"", citations:[], meta:err.message || String(err), showRetry:true});
      showError(err.message || String(err));
    } finally { ragBusy = false; renderHealth(); }
  }

  async function refreshLibraryDiscussion() {
    if (ragBusy || !EMBED_ROOT || typeof window.parent.biggyWorkspaceRefreshDiscussion !== "function") return;
    const sessionId = parentBiggyConversationSessionId();
    const revision = ragSearchRevision;
    ragBusy = true; renderHealth();
    try {
      const result = await window.parent.biggyWorkspaceRefreshDiscussion(libraryModuleContext);
      if (revision !== ragSearchRevision || parentBiggyConversationSessionId() !== sessionId) return;
      if (result.status === "no_record") { showError("No retained Library request in this conversation."); return; }
      paintLibraryDiscussion(result);
    } catch (err) {
      if (revision !== ragSearchRevision || parentBiggyConversationSessionId() !== sessionId) return;
      const terminal = err.workspace_terminal;
      if (terminal) paintLibraryDiscussion(terminal);
      else showError(err.message || String(err));
    } finally { ragBusy = false; renderHealth(); }
  }

  function shiftFocus(days) {
    const d = parseLocal(`${focusDate}T12:00:00`);
    d.setDate(d.getDate() + days);
    focusDate = isoDate(d);
  }

  function stepFocus(dir) {
    if (view === "month" && CalendarLayers) focusDate = CalendarLayers.shiftMonth(focusDate, dir);
    else shiftFocus(view === "week" ? 7 * dir : dir);
  }

  document.getElementById("nav-prev").addEventListener("click", async () => {
    stepFocus(-1);
    await refresh();
  });
  document.getElementById("nav-next").addEventListener("click", async () => {
    stepFocus(1);
    await refresh();
  });
  document.getElementById("nav-today").addEventListener("click", async () => {
    focusDate = isoDate(new Date());
    await refresh();
  });
  document.getElementById("view-day").addEventListener("click", async () => {
    view = "day";
    await refresh();
  });
  document.getElementById("view-week").addEventListener("click", async () => {
    view = "week";
    await refresh();
  });
  document.getElementById("view-month").addEventListener("click", async () => {
    view = "month";
    await refresh();
  });

  for (const id of ["filter-open", "filter-done", "filter-capture"]) {
    document.getElementById(id).addEventListener("change", () => {
      renderInbox();
      renderCanvas();
    });
  }

  document.getElementById("command-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const submitter = ev.submitter && ev.submitter.id ? ev.submitter.id : "ai-command-btn";
    if (submitter === "ai-command-btn") {
      const input = document.getElementById("command-input");
      await runTopChiefAsk(input ? input.value : "");
      return;
    }
    const route = IdeaHandoff && IdeaHandoff.classifyTopCommandSubmit
      ? IdeaHandoff.classifyTopCommandSubmit(submitter)
      : { kind: "search", enqueue: false, filterSearch: true };
    const value = document.getElementById("command-input").value.trim();
    if (route.filterSearch) {
      queryFilter = value;
      renderInbox();
      renderCanvas();
      return;
    }
  });

  document.getElementById("command-input")?.addEventListener("keydown", async (ev) => {
    if (ev.key !== "Enter" || ev.isComposing || ev.keyCode === 229
        || ev.shiftKey || ev.ctrlKey || ev.metaKey || ev.altKey || ev.repeat) return;
    ev.preventDefault();
    await runTopChiefAsk(ev.currentTarget.value);
  });

  document.getElementById("ai-command-btn")?.addEventListener("click", async () => {
    const input = document.getElementById("command-input");
    await runTopChiefAsk(input ? input.value : "");
  });

  document.getElementById("chief-top-refresh")?.addEventListener("click", () => refreshTopChiefConversation());
  document.getElementById("chief-top-followup-btn")?.addEventListener("click", () => queueTopChiefFollowUp());
  document.getElementById("chief-top-copy")?.addEventListener("click", () => copyTopChiefConversation());

  const aiRetryBtn = document.getElementById("ai-retry");
  if (aiRetryBtn) {
    aiRetryBtn.textContent = "Refresh";
    aiRetryBtn.addEventListener("click", async () => {
      await refreshBiggyDiscussion();
    });
  }

  const ragForm = document.getElementById("rag-form");
  if (ragForm) {
    ragForm.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const input = document.getElementById("rag-input");
      await runRagSearch(input ? input.value : "");
    });
  }
  document.getElementById("rag-clear")?.addEventListener("click", () => {
    ++ragSearchRevision;
    lastRagQuery = "";
    const input = document.getElementById("rag-input");
    if (input) input.value = "";
    setRagPanel({loading:false, answer:"", citations:[], meta:"", showRetry:false});
    showError("");
    input?.focus({preventScroll:true});
  });

  const ragRetryBtn = document.getElementById("rag-retry");
  if (ragRetryBtn) {
    ragRetryBtn.textContent = "Refresh";
    ragRetryBtn.title = "Check the existing Library request without resending";
    ragRetryBtn.addEventListener("click", async () => {
      await refreshLibraryDiscussion();
    });
  }

  document.getElementById("capture-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    const title = String(fd.get("title") || "").trim();
    const notes = String(fd.get("notes") || "");
    const checked = IdeaHandoff
      ? IdeaHandoff.validateCapturePayload(title, notes)
      : { ok: !!title, body: { title, notes }, error: "Capture text is required." };
    if (!checked.ok) {
      showError(checked.error || "Capture text is required.");
      return;
    }
    try {
      await api("/api/v1/capture", {
        method: "POST",
        body: JSON.stringify(checked.body),
      });
      ev.target.reset();
      await refresh();
      showError("");
      document.getElementById("capture-title").focus();
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  document.getElementById("project-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      await api("/api/v1/projects", {
        method: "POST",
        body: JSON.stringify({ name: fd.get("name") }),
      });
      ev.target.reset();
      await refresh();
      showError("");
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  document.getElementById("task-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    const due = fd.get("due_on") || null;
    const body = {
      title: fd.get("title"),
      priority: fd.get("priority"),
      due_on: due || null,
      project_id: fd.get("project_id") || null,
      scheduled_start: null,
      scheduled_end: null,
      all_day: false,
    };
    try {
      await api("/api/v1/tasks", { method: "POST", body: JSON.stringify(body) });
      ev.target.reset();
      document.getElementById("task-due").value = "";
      await refresh();
      showError("");
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  document.getElementById("run-worker").addEventListener("click", async () => {
    try {
      await api("/api/v1/jobs/worker/run", { method: "POST", body: JSON.stringify({}) });
      await refresh();
      showError("");
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  document.getElementById("open-senses-drawer").addEventListener("click", openSensesDrawer);
  document.getElementById("close-senses-drawer").addEventListener("click", closeSensesDrawer);
  document.getElementById("emergency-stop").addEventListener("click", () => emergencyStop("owner_stop"));
  document.getElementById("control-stop-btn").addEventListener("click", () => emergencyStop("owner_stop"));

  document.getElementById("focus-start").addEventListener("click", async () => {
    const taskId = document.getElementById("focus-task").value;
    if (!taskId) {
      showError("Select a task for focus.");
      return;
    }
    try {
      const result = await command("focus_start", { task_id: taskId, duration_seconds: 25 * 60 });
      activeFocusId = result.session && result.session.id;
      await refresh();
      showError("");
    } catch (err) {
      showError(err.message || String(err));
    }
  });
  document.getElementById("focus-pause").addEventListener("click", async () => {
    if (!activeFocusId) return showError("No active focus session.");
    try {
      await command("focus_pause", { session_id: activeFocusId });
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  });
  document.getElementById("focus-resume").addEventListener("click", async () => {
    if (!activeFocusId) return showError("No active focus session.");
    try {
      await command("focus_resume", { session_id: activeFocusId });
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  });
  document.getElementById("focus-snooze").addEventListener("click", async () => {
    if (!activeFocusId) return showError("No active focus session.");
    try {
      await command("focus_snooze", { session_id: activeFocusId, minutes: 5 });
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  });
  document.getElementById("focus-stop").addEventListener("click", async () => {
    if (!activeFocusId) return showError("No active focus session.");
    try {
      await command("focus_stop", { session_id: activeFocusId });
      activeFocusId = null;
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  document.getElementById("vision-capture").addEventListener("click", captureScreenFrame);
  document.getElementById("vision-analyze").addEventListener("click", analyzeVision);
  document.getElementById("vision-save").addEventListener("click", saveVisionEvidence);
  document.getElementById("vision-attach").addEventListener("click", attachVision);
  document.getElementById("vision-discard").addEventListener("click", discardVision);
  document.getElementById("vision-file").addEventListener("change", async (ev) => {
    const file = ev.target.files && ev.target.files[0];
    ev.target.value = "";
    try {
      await intakeVisionFile(file);
    } catch (err) {
      showError(withLoadedImageHint(err.message || String(err)));
    }
  });
  document.getElementById("focus-task").addEventListener("change", (ev) => {
    loadEvidenceForTask(ev.target.value);
  });
  refreshVisionCapability();

  document.getElementById("gestures-enable").addEventListener("change", async (ev) => {
    try {
      await command("gestures_enable", { enabled: ev.target.checked });
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  });
  for (const btn of document.querySelectorAll("[data-gesture]")) {
    btn.addEventListener("click", async () => {
      try {
        await applyGestureAction(btn.getAttribute("data-gesture"));
        showError("");
      } catch (err) {
        showError(err.message || String(err));
      }
    });
  }

  document.getElementById("guidance-demo").addEventListener("click", async () => {
    try {
      await command("guidance_show", { x: 0.72, y: 0.28, label: "Look here" });
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  });
  document.getElementById("guidance-clear").addEventListener("click", async () => {
    try {
      await command("guidance_clear", {});
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  document.getElementById("control-device").addEventListener("change", async (ev) => {
    try {
      await command("control_select_device", { device_id: ev.target.value });
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  });
  document.getElementById("control-preview").addEventListener("click", async () => {
    try {
      const controlCommand = document.getElementById("control-command").value;
      const result = await command("control_preview", { control_command: controlCommand });
      pendingControlPreviewId = result.preview && result.preview.id;
      document.getElementById("control-run").disabled = !pendingControlPreviewId;
      const out = document.getElementById("control-preview-out");
      out.hidden = false;
      out.textContent = JSON.stringify(result.preview, null, 2);
      await refresh();
      await refreshControlAudit();
      showError("");
    } catch (err) {
      showError(err.message || String(err));
    }
  });
  document.getElementById("control-run").addEventListener("click", async () => {
    if (!pendingControlPreviewId) {
      showError("Preview required before run.");
      return;
    }
    try {
      await command("control_run", { preview_id: pendingControlPreviewId });
      pendingControlPreviewId = null;
      document.getElementById("control-run").disabled = true;
      await refresh();
      await refreshControlAudit();
      showError("");
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  document.getElementById("calendar-refresh").addEventListener("click", () => {
    calendarState.rangeKey = "";
    todayState.officeRangeKey = "";
    refreshWeather();
    ensureTodaySources();
    if (layerState.on) refreshFootballLayer(true);
  });
  document.getElementById("check-mail").addEventListener("click", checkMail);
  document.getElementById("check-phone").addEventListener("click", checkPhone);
  document.getElementById("open-hal-glass").addEventListener("click", () => openHalEntry(""));
  document.getElementById("close-hal-glass").addEventListener("click", closeHalGlass);
  document.getElementById("hal-dash-refresh").addEventListener("click", refreshHalDashboards);
  document.getElementById("open-library-search")?.addEventListener("click", openLibrarySearch);
  document.getElementById("close-library-search")?.addEventListener("click", closeLibrarySearch);
  document.getElementById("open-mail").addEventListener("click", openMail);
  document.getElementById("close-mail").addEventListener("click", closeMail);
  document.getElementById("mail-search-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    loadMail(document.getElementById("mail-query").value);
  });
  document.getElementById("mail-inbox").addEventListener("click", () => {
    document.getElementById("mail-query").value = "";
    loadMail("");
  });
  document.getElementById("mail-refresh").addEventListener("click", () => loadMail(mailState.query));
  document.getElementById("reconnect-phone").addEventListener("click", reconnectPhone);
  document.getElementById("open-phone").addEventListener("click", openPhoneControls);
  document.getElementById("close-phone").addEventListener("click", closePhoneControls);
  function trapTaskDialogKeys(ev, close) {
    if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); close(); return; }
    if (ev.key !== 'Tab') return;
    const controls=[...ev.currentTarget.querySelectorAll('button, input, textarea, select, a[href], summary, [tabindex]')].filter(e=>!e.disabled && e.tabIndex >= 0 && e.getClientRects().length);
    if (!controls.length) { ev.preventDefault(); return; }
    const first=controls[0],last=controls[controls.length-1];
    if (ev.shiftKey && document.activeElement===first) {ev.preventDefault();last.focus();}
    else if (!ev.shiftKey && document.activeElement===last) {ev.preventDefault();first.focus();}
  }
  document.getElementById('task-focus-dialog')?.addEventListener('keydown', ev => trapTaskDialogKeys(ev, closeTaskFocus));
  document.getElementById('idea-handoff-dialog')?.addEventListener('keydown', ev => trapTaskDialogKeys(ev, closeIdeaHandoff));
  document.getElementById("close-task-focus")?.addEventListener("click", closeTaskFocus);
  document.getElementById("close-idea-handoff")?.addEventListener("click", closeIdeaHandoff);
  document.getElementById("idea-handoff-cancel")?.addEventListener("click", closeIdeaHandoff);
  document.getElementById("idea-handoff-send")?.addEventListener("click", sendIdeaToChief);
  document.getElementById("idea-handoff-copy")?.addEventListener("click", copyIdeaHandoff);
  document.getElementById("idea-handoff-load-outbox")?.addEventListener("click", loadChiefOutbox);
  document.getElementById("idea-handoff-question")?.addEventListener("input", refreshHandoffPreview);
  document.getElementById("chief-outbox-select")?.addEventListener("change", onOutboxSelectChange);
  document.getElementById("chief-outbox-claim")?.addEventListener("click", () => outboxAction("claim"));
  document.getElementById("chief-outbox-submitting")?.addEventListener("click", () => outboxAction("submitting"));
  document.getElementById("chief-outbox-delivered")?.addEventListener("click", () => {
    const turn = document.getElementById("chief-outbox-turn-id");
    const evidence = document.getElementById("chief-outbox-evidence");
    const req = ideaUi.outboxRequest;
    const relay = ensureRelayInstanceField();
    if (req && req.state === "ambiguous" && IdeaHandoff && IdeaHandoff.buildAmbiguousRecoveryBody) {
      const built = IdeaHandoff.buildAmbiguousRecoveryBody(
        req,
        relay,
        turn ? turn.value : "",
        evidence ? evidence.value : ""
      );
      if (!built.ok) {
        const status = document.getElementById("chief-outbox-inspect-status");
        if (status) status.textContent = built.error || "Ambiguous recovery blocked.";
        return;
      }
      outboxAction("delivered", built.body);
      return;
    }
    outboxAction("delivered", { native_turn_id: turn ? turn.value.trim() : "" });
  });
  document.getElementById("chief-outbox-ack")?.addEventListener("click", () => {
    const responseId = document.getElementById("chief-outbox-response-id");
    const evidence = document.getElementById("chief-outbox-evidence");
    const turn = document.getElementById("chief-outbox-turn-id");
    outboxAction("acknowledged", {
      response_id: responseId ? responseId.value.trim() : "",
      receipt_evidence: evidence ? evidence.value : "",
      native_turn_id: turn ? turn.value.trim() : "",
    });
  });
  document.getElementById("chief-outbox-reply")?.addEventListener("click", () => {
    const textEl = document.getElementById("chief-outbox-assistant-text");
    const relay = ensureRelayInstanceField();
    const req = ideaUi.outboxRequest;
    const status = document.getElementById("chief-outbox-inspect-status");
    if (!IdeaHandoff || !IdeaHandoff.buildRecordReplyBody) {
      if (status) status.textContent = "Reply helper unavailable.";
      return;
    }
    const built = IdeaHandoff.buildRecordReplyBody(req, relay, textEl ? textEl.value : "");
    if (!built.ok) {
      if (status) status.textContent = built.error || "Record reply blocked.";
      return;
    }
    outboxAction("reply", built.body);
  });
  document.getElementById("chief-outbox-followup")?.addEventListener("click", queueFollowUp);
  document
    .getElementById("chief-outbox-refresh-chain")
    ?.addEventListener("click", refreshConversationChain);
  document.getElementById("chief-outbox-copy-chain")?.addEventListener("click", copyConversationChain);
  document.getElementById("chief-outbox-fail")?.addEventListener("click", () =>
    outboxAction("fail", { reason: "pre_send_failure" })
  );
  document.getElementById("chief-outbox-ambiguous")?.addEventListener("click", () =>
    outboxAction("ambiguous", { reason: "post_submit_ambiguous" })
  );
  document.getElementById("close-idea-decision")?.addEventListener("click", closeIdeaDecision);
  document.getElementById("idea-decision-cancel")?.addEventListener("click", closeIdeaDecision);
  document.getElementById("idea-decision-confirm")?.addEventListener("click", confirmIdeaDecision);
  document.getElementById("idea-decision-conclusion")?.addEventListener("input", refreshDecisionPreview);
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    if (!document.getElementById("idea-handoff-dialog")?.hidden) closeIdeaHandoff();
    else if (!document.getElementById("idea-decision-dialog")?.hidden) closeIdeaDecision();
    else if (!document.getElementById("task-focus-dialog")?.hidden) closeTaskFocus();
    else if (!document.getElementById("hal-glass-dialog").hidden) closeHalGlass();
    else if (!document.getElementById("phone-dialog").hidden) closePhoneControls();
    else if (!document.getElementById("mail-dialog").hidden) closeMail();
    else if (!document.getElementById("library-search-dialog")?.hidden) closeLibrarySearch();
  });

  // —— Action toolbar (labeled popovers; Library search opens in-GUI dialog) ——
  // One popover at a time; Escape / outside pointer / tabbing away closes it. Actions that open
  // a dialog close the popover first and return focus to its trigger when the dialog closes.
  // Mode switch: Planner (default) | Operations — last choice per browser (localStorage).
  const toolbar = document.getElementById("action-toolbar");
  let openToolbar = null;
  let toolbarReturn = null;
  const MenuMode = window.BiggyMenuMode || null;
  let workspaceMode = MenuMode ? MenuMode.readMode() : "planner";

  function applyWorkspaceMode(mode) {
    const next = MenuMode ? MenuMode.writeMode(mode) : (mode === "operations" ? "operations" : "planner");
    workspaceMode = next;
    const plannerCluster = document.getElementById("toolbar-planner");
    const opsCluster = document.getElementById("toolbar-operations");
    const plannerBtn = document.getElementById("mode-planner");
    const opsBtn = document.getElementById("mode-operations");
    const isPlanner = next === "planner";
    if (plannerCluster) plannerCluster.hidden = !isPlanner;
    if (opsCluster) opsCluster.hidden = isPlanner;
    if (plannerBtn) {
      plannerBtn.classList.toggle("active", isPlanner);
      plannerBtn.setAttribute("aria-pressed", isPlanner ? "true" : "false");
    }
    if (opsBtn) {
      opsBtn.classList.toggle("active", !isPlanner);
      opsBtn.setAttribute("aria-pressed", isPlanner ? "false" : "true");
    }
    if (openToolbar) closeToolbarMenu(false);
  }

  applyWorkspaceMode(workspaceMode);
  const modePlannerBtn = document.getElementById("mode-planner");
  const modeOpsBtn = document.getElementById("mode-operations");
  if (modePlannerBtn) modePlannerBtn.addEventListener("click", () => applyWorkspaceMode("planner"));
  if (modeOpsBtn) modeOpsBtn.addEventListener("click", () => applyWorkspaceMode("operations"));

  // —— Records (read-only Views registers + canonical markdown) ——
  const Records = window.BiggyRecordsPanel || null;
  let recordsController = null;

  function recordsSetStatus(msg) {
    const el = document.getElementById("records-status");
    if (el) el.textContent = msg || "";
  }

  function recordsRowCountLabel(rec) {
    if (!rec || rec.row_count == null) return "unknown";
    return String(rec.row_count);
  }

  function recordsRegisterEmptyLabel(data) {
    if (data && data.parse_error) return "Register parse error.";
    if (data && data.malformed_utf8) {
      return data.truncated
        ? "Register truncated; malformed UTF-8."
        : "Register has malformed UTF-8.";
    }
    if (data && data.truncated) return "Register truncated (header only).";
    return "No rows.";
  }

  function recordsDocumentStatusLabel(data) {
    if (!data) return "";
    if (data.malformed_utf8) {
      return data.truncated
        ? "Document truncated; malformed UTF-8."
        : "Document has malformed UTF-8.";
    }
    if (data.truncated) return "Document truncated.";
    return "";
  }

  function recordsRegisterStatusSuffix(data) {
    if (!data) return "";
    const parts = [];
    if (data.parse_error) parts.push("parse error");
    if (data.malformed_utf8) parts.push("malformed UTF-8");
    if (data.truncated) parts.push("truncated");
    return parts.length ? ` (${parts.join("; ")})` : "";
  }

  function recordsClearDocument() {
    const pathEl = document.getElementById("records-document-path");
    const bodyEl = document.getElementById("records-document-body");
    const statusEl = document.getElementById("records-document-status");
    if (pathEl) pathEl.textContent = "";
    if (bodyEl) {
      bodyEl.textContent = "";
      bodyEl.hidden = true;
    }
    if (statusEl) {
      statusEl.hidden = false;
      statusEl.textContent =
        "Select a register row with an evidence source, or open a canonical markdown path.";
    }
  }

  function recordsHideDetail() {
    const wrap = document.getElementById("records-detail-wrap");
    const heading = document.getElementById("records-detail-heading");
    const head = document.getElementById("records-detail-head");
    const rows = document.getElementById("records-detail-rows");
    if (wrap) wrap.hidden = true;
    if (heading) heading.hidden = true;
    if (head) head.innerHTML = "";
    if (rows) rows.innerHTML = "";
  }

  function renderRecordsDetail(data) {
    const wrap = document.getElementById("records-detail-wrap");
    const heading = document.getElementById("records-detail-heading");
    const thead = document.getElementById("records-detail-head");
    const tbody = document.getElementById("records-detail-rows");
    if (!wrap || !thead || !tbody || !Records) return;
    wrap.hidden = false;
    if (heading) {
      heading.hidden = false;
      heading.textContent = data.name ? `Rows: ${data.name}` : "Register rows";
    }
    thead.innerHTML = "";
    tbody.innerHTML = "";
    const columns = Array.isArray(data.columns) ? data.columns : [];
    const hr = document.createElement("tr");
    for (const col of columns) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = col;
      hr.appendChild(th);
    }
    if (!columns.length) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = "(no columns)";
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    const rows = Array.isArray(data.rows) ? data.rows : [];
    if (!rows.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = Math.max(columns.length, 1);
      td.className = "meta";
      td.textContent = recordsRegisterEmptyLabel(data);
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    for (const row of rows) {
      const tr = document.createElement("tr");
      const cells = Array.isArray(row) ? row : [];
      const width = Math.max(columns.length, cells.length);
      for (let i = 0; i < width; i++) {
        const td = document.createElement("td");
        const val = cells[i] != null ? String(cells[i]) : "";
        const docPath = Records.canonicalDocPath(val);
        if (docPath) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "secondary small";
          btn.textContent = val;
          btn.addEventListener("click", () => loadRecordsDocument(docPath));
          td.appendChild(btn);
        } else {
          td.textContent = val;
        }
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
  }

  function paintRecordsList(data) {
    const tbody = document.getElementById("records-register-rows");
    const classified = Records.classifyRecords(200, data, null);
    recordsSetStatus(classified.message);
    if (!tbody) return;
    tbody.innerHTML = "";
    if (classified.state !== "ready") {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 4;
      td.className = "meta";
      td.textContent = classified.message;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    for (const rec of classified.records) {
      const tr = document.createElement("tr");
      const nameTd = document.createElement("td");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "secondary small";
      btn.textContent = rec.name || "";
      btn.addEventListener("click", () => loadRecordsRegister(rec.name));
      nameTd.appendChild(btn);
      const badge = Records.missingBadge(rec);
      if (badge) {
        const span = document.createElement("span");
        span.className = "meta";
        span.textContent = ` ${badge}`;
        nameTd.appendChild(span);
      }
      const colsTd = document.createElement("td");
      colsTd.textContent = Array.isArray(rec.columns) ? rec.columns.join(", ") : "";
      const rowsTd = document.createElement("td");
      rowsTd.textContent = recordsRowCountLabel(rec);
      const updTd = document.createElement("td");
      updTd.textContent = rec.mtime_iso || "";
      tr.append(nameTd, colsTd, rowsTd, updTd);
      tbody.appendChild(tr);
    }
  }

  function paintRecordsListError(err) {
    const tbody = document.getElementById("records-register-rows");
    const classified = Records.classifyRecords(0, null, err.message || String(err));
    recordsSetStatus(classified.message);
    if (!tbody) return;
    tbody.innerHTML = "";
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 4;
    td.className = "meta";
    td.textContent = classified.message;
    tr.appendChild(td);
    tbody.appendChild(tr);
  }

  function paintRecordsDocumentStart(path, ok) {
    const pathEl = document.getElementById("records-document-path");
    const bodyEl = document.getElementById("records-document-body");
    const statusEl = document.getElementById("records-document-status");
    if (pathEl) pathEl.textContent = path || "";
    if (bodyEl) {
      bodyEl.textContent = "";
      bodyEl.hidden = true;
    }
    if (!statusEl) return;
    statusEl.hidden = false;
    statusEl.textContent = ok ? "Loading document…" : "Not a canonical markdown path.";
  }

  function paintRecordsDocument(data) {
    const bodyEl = document.getElementById("records-document-body");
    const statusEl = document.getElementById("records-document-status");
    if (bodyEl) {
      bodyEl.textContent = data.content != null ? String(data.content) : "";
      bodyEl.hidden = false;
    }
    if (!statusEl) return;
    const label = recordsDocumentStatusLabel(data);
    if (label) {
      statusEl.hidden = false;
      statusEl.textContent = label;
    } else {
      statusEl.textContent = "";
      statusEl.hidden = true;
    }
  }

  function paintRecordsDocumentError(err, path) {
    const bodyEl = document.getElementById("records-document-body");
    const statusEl = document.getElementById("records-document-status");
    if (bodyEl) {
      bodyEl.textContent = "";
      bodyEl.hidden = true;
    }
    if (!statusEl) return;
    statusEl.hidden = false;
    const msg = err.message || String(err);
    statusEl.textContent = /not_found|404/i.test(msg)
      ? `Source missing (moved or deleted): ${path}`
      : `Failed to load document: ${msg}`;
  }

  if (Records && typeof Records.createRecordsController === "function") {
    recordsController = Records.createRecordsController({
      registerUrl: (name) => Records.registerUrl(name),
      documentUrl: (path) => Records.documentUrl(path),
      fetchList: () => api(Records.listUrl()),
      fetchRegister: (url) => api(url),
      fetchDocument: (url) => api(url),
      onListStart() {
        const tbody = document.getElementById("records-register-rows");
        recordsSetStatus("Loading registers…");
        recordsHideDetail();
        recordsClearDocument();
        if (tbody) tbody.innerHTML = "";
      },
      onList: paintRecordsList,
      onListError: paintRecordsListError,
      onInvalidRegister() {
        recordsSetStatus("Invalid register name.");
      },
      onRegisterStart(name) {
        recordsSetStatus(`Loading ${name}…`);
        recordsHideDetail();
        recordsClearDocument();
      },
      onRegister(data, name) {
        renderRecordsDetail(data);
        recordsSetStatus(`${name}${recordsRegisterStatusSuffix(data)}`);
      },
      onRegisterError(err, name) {
        recordsHideDetail();
        const msg = err.message || String(err);
        recordsSetStatus(
          /not_found|404/i.test(msg) ? `Register missing: ${name}` : `Failed to load ${name}: ${msg}`
        );
      },
      onDocumentStart: paintRecordsDocumentStart,
      onDocument: paintRecordsDocument,
      onDocumentError: paintRecordsDocumentError,
    });
  }

  async function loadRecordsDocument(path) {
    if (!recordsController) return;
    return recordsController.loadDocument(path);
  }

  async function loadRecordsRegister(name) {
    if (!recordsController) return;
    return recordsController.loadRegister(name);
  }

  async function loadRecordsList() {
    if (!recordsController) {
      recordsSetStatus("Records helpers unavailable.");
      return;
    }
    return recordsController.loadList();
  }

  function closeToolbarMenu(returnFocus) {
    if (!openToolbar) return;
    const { trigger, pop } = openToolbar;
    const recordsOpen = pop && pop.id === "records-panel";
    pop.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    openToolbar = null;
    if (recordsOpen && recordsController) recordsController.invalidatePending();
    if (returnFocus) trigger.focus({ preventScroll: true });
  }

  function openToolbarMenu(trigger) {
    const pop = document.getElementById(trigger.getAttribute("aria-controls"));
    if (!pop) return;
    closeToolbarMenu(false);
    pop.hidden = false;
    pop.classList.remove("align-right");
    trigger.setAttribute("aria-expanded", "true");
    openToolbar = { trigger, pop };
    if (pop.id !== "records-panel") {
      const rect = pop.getBoundingClientRect();
      if (rect.right > document.documentElement.clientWidth - 4) pop.classList.add("align-right");
    }
    const first = pop.querySelector("textarea:not([disabled]), input:not([disabled]), select:not([disabled]), button:not([disabled]), a[href]");
    if (first) first.focus({ preventScroll: true });
  }

  function toolbarMenuContains(target) {
    return Boolean(
      openToolbar
      && target
      && (openToolbar.trigger.contains(target) || openToolbar.pop.contains(target))
    );
  }

  function restoreToolbarFocus() {
    const target = toolbarReturn;
    toolbarReturn = null;
    if (target && document.contains(target)) target.focus({ preventScroll: true });
  }

  if (toolbar) {
    for (const trigger of toolbar.querySelectorAll(".tb-trigger")) {
      trigger.addEventListener("click", () => {
        if (openToolbar && openToolbar.trigger === trigger) closeToolbarMenu(true);
        else {
          openToolbarMenu(trigger);
          if (trigger.getAttribute("aria-controls") === "records-panel") loadRecordsList();
        }
      });
    }
    for (const id of ["open-mail", "open-phone", "open-hal-glass"]) {
      const btn = document.getElementById(id);
      if (!btn) continue;
      btn.addEventListener("click", () => {
        if (openToolbar && openToolbar.pop.contains(btn)) {
          toolbarReturn = openToolbar.trigger;
          closeToolbarMenu(false);
        }
      }, true);
    }
    for (const form of toolbar.querySelectorAll("form")) {
      form.addEventListener("submit", () => setTimeout(() => closeToolbarMenu(true), 0));
    }
    const closeRecords = document.getElementById("close-records");
    if (closeRecords) closeRecords.addEventListener("click", () => closeToolbarMenu(true));
    toolbar.addEventListener("focusout", (ev) => {
      if (openToolbar && ev.relatedTarget && !toolbarMenuContains(ev.relatedTarget)) closeToolbarMenu(false);
    });
    document.addEventListener("pointerdown", (ev) => {
      if (openToolbar && !toolbarMenuContains(ev.target)) closeToolbarMenu(false);
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && openToolbar) {
        ev.stopImmediatePropagation();
        closeToolbarMenu(true);
      }
    }, true);
    // Narrow layouts keep the planner bar sticky; the toolbar sticks directly beneath it.
    const plannerTop = document.querySelector(".planner-top");
    if (plannerTop && typeof ResizeObserver === "function") {
      new ResizeObserver(() => {
        document.documentElement.style.setProperty("--planner-top-h", `${plannerTop.offsetHeight}px`);
      }).observe(plannerTop);
    }
  }
  renderPhone();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && Date.now() - lastAiProbeAt > 60000 && !aiBusy) probeAiHealthOnce();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible" || !todayState.started) return;
    renderReadiness(); // Reproject existing observations; no provider/device request.
    if (!CalendarOverlay) return;
    if (CalendarOverlay.freshness(calendarState.fetchedAt, Date.now()) === "stale") {
      calendarState.rangeKey = "";
      ensureTodaySources();
    }
  });
  if (!EMBED_ROOT) {
    document.getElementById("hal-glass-note").textContent =
      "Open here works inside Biggy; from this address use the existing dashboard link.";
  }

  armPhysicalCancel();

  (async () => {
    try {
      const probe = await api("/api/v1/session");
      const decision = Bootstrap && typeof Bootstrap.resolve === "function"
        ? Bootstrap.resolve({ embedded: Boolean(EMBED_ROOT), sessionState: probe.state })
        : { kind: "entry", message: "Open Workspace in Biggy to use your existing Biggy session." };
      if (decision.kind === "app") {
        await refresh();
        await probeAiHealthOnce();
        await probeHermesIntegrationsOnce();
        showApp();
        showError("");
        return;
      }
      showWorkspaceEntry(decision.message);
      showError("");
    } catch (err) {
      const raw = err && err.message ? err.message : String(err);
      const decision = Bootstrap && typeof Bootstrap.resolve === "function"
        ? Bootstrap.resolve({ embedded: Boolean(EMBED_ROOT), error: raw })
        : { kind: "entry", message: "Open Workspace in Biggy to use your existing Biggy session." };
      showWorkspaceEntry(decision.message);
      showError("");
    }
  })();
})();
