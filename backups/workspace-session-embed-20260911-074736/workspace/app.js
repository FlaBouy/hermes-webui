(() => {
  const HOUR_H = 48;
  const SNAP_MIN = 15;

  const passwordInput = document.getElementById("owner-password");
  const submitBtn = document.getElementById("owner-submit");
  const logoutBtn = document.getElementById("logout");
  const app = document.getElementById("app");
  const authPanel = document.getElementById("auth-panel");
  const authTitle = document.getElementById("auth-title");
  const authHint = document.getElementById("auth-hint");
  const errorEl = document.getElementById("error");

  let mode = "login_required";
  let view = "day";
  let focusDate = isoDate(new Date());
  let planner = null;
  let queryFilter = "";
  let dragState = null;
  let activeFocusId = null;
  let pendingControlPreviewId = null;
  let visionFrame = null; // { blob, dataUrl, contentType, capturedAt, source }
  let visionResult = null; // { text, provenance }
  let controlArmed = false;

  function showError(msg) {
    errorEl.hidden = !msg;
    errorEl.textContent = msg || "";
  }

  function setAuthMode(next) {
    mode = next;
    if (next === "setup_required") {
      authTitle.textContent = "Set owner password";
      authHint.textContent = "Choose a password you control. You can rotate it later. Minimum 16 characters.";
      submitBtn.textContent = "Set password";
      passwordInput.autocomplete = "new-password";
    } else {
      authTitle.textContent = "Owner sign-in";
      authHint.textContent = "Use the owner password you control. This is not a developer API token.";
      submitBtn.textContent = "Sign in";
      passwordInput.autocomplete = "current-password";
    }
  }

  async function api(path, options = {}) {
    const headers = Object.assign(
      { "Content-Type": "application/json" },
      options.headers || {}
    );
    const res = await fetch(path, Object.assign({ credentials: "same-origin" }, options, { headers }));
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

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
    authPanel.hidden = true;
    app.hidden = false;
    logoutBtn.hidden = false;
    applyCockpitPanelDeepLink();
  }

  /**
   * ARGUS cockpit VISION menu receiving half.
   * After owner auth only (via showApp): open Senses & Control and focus an
   * allowlisted section. Never runs commands, capture, permissions, or guidance.
   * @returns {boolean} true when an allowlisted ?panel= was applied
   */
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

  function showAuth(next) {
    setAuthMode(next);
    authPanel.hidden = false;
    app.hidden = true;
    logoutBtn.hidden = true;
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
    if (view === "week") {
      const days = planner && planner.days ? planner.days : [focusDate];
      el.textContent = `Week ${days[0]} → ${days[days.length - 1]}`;
    } else {
      el.textContent = focusDate === isoDate(new Date()) ? `Today · ${focusDate}` : focusDate;
    }
    document.getElementById("view-day").classList.toggle("active", view === "day");
    document.getElementById("view-week").classList.toggle("active", view === "week");
    document.getElementById("task-due").value = focusDate;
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
      li.style.borderLeftColor = projectColor(task.project_id);
      li.innerHTML =
        `<strong>${escapeHtml(task.title)}</strong>` +
        `<span class="meta"> ${escapeHtml(task.priority)}` +
        `${task.due_on ? " · due " + escapeHtml(task.due_on) : ""}</span>` +
        `<span class="provenance provenance-${escapeHtml(task.provenance || "synthetic")}">${escapeHtml(task.provenance || "synthetic")}</span>`;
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
    for (const g of (planner && planner.gaps) || []) {
      const sh = String(Math.floor(g.start_minute / 60)).padStart(2, "0");
      const sm = String(g.start_minute % 60).padStart(2, "0");
      const eh = String(Math.floor(g.end_minute / 60)).padStart(2, "0");
      const em = String(g.end_minute % 60).padStart(2, "0");
      rows.push(`<li>Gap ${sh}:${sm}–${eh}:${em} (${g.minutes}m)</li>`);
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
    const chip = document.getElementById("integration-chip");
    const aiBtn = document.getElementById("ai-command-btn");
    if (ai && ai.state === "unconfigured") {
      chip.textContent = "AI unavailable · ARGUS/RAG unconfigured";
      chip.className = "integration-chip warn";
      aiBtn.disabled = true;
      aiBtn.title = ai.detail || "AI unavailable";
    } else if (ai && !ai.available) {
      chip.textContent = `AI ${ai.state} · integrations guarded`;
      chip.className = "integration-chip warn";
      aiBtn.disabled = true;
    } else {
      chip.textContent = "Integrations observed";
      chip.className = "integration-chip";
      aiBtn.disabled = !(ai && ai.available);
    }

    const activity = document.getElementById("activity-list");
    activity.innerHTML = "";
    for (const item of (planner && planner.activity) || []) {
      const li = document.createElement("li");
      const provenance = item.after && item.after.provenance ? ` · ${item.after.provenance}` : "";
      li.innerHTML = `<strong>${escapeHtml(item.action)}</strong> ${escapeHtml(item.entity_type)} ` +
        `<span class="meta">${escapeHtml(item.at)} · ${escapeHtml(String(item.entity_id).slice(0, 8))}…${escapeHtml(provenance)}</span>`;
      activity.appendChild(li);
    }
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
      shiftFocus(view === "week" ? -7 : -1);
      await refresh();
    } else if (action === "nav_next") {
      shiftFocus(view === "week" ? 7 : 1);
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

  function canvasToBlob(canvas) {
    return new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
  }

  async function blobToBase64(blob) {
    const buf = await blob.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let binary = "";
    for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
    return btoa(binary);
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
        video: { displaySurface: "browser" },
        audio: false,
        preferCurrentTab: true,
      });
      const track = stream.getVideoTracks()[0];
      const settings = track.getSettings ? track.getSettings() : {};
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
      const source = settings.displaySurface || "screen_share";
      visionFrame = {
        blob,
        contentType: "image/png",
        capturedAt,
        source,
      };
      visionResult = null;
      canvas.hidden = false;
      document.getElementById("vision-text").hidden = true;
      document.getElementById("vision-analyze").disabled = false;
      document.getElementById("vision-attach").disabled = true;
      document.getElementById("vision-discard").disabled = false;
      document.getElementById("vision-meta").textContent =
        `Source: ${source} · captured ${capturedAt} · not retained`;
      await command("capture_preview_ack", { source, captured_at: capturedAt });
      await refresh();
      showError("");
    } catch (err) {
      if (stream) stream.getTracks().forEach((t) => t.stop());
      showError(err.message || String(err));
    }
  }

  async function discardVision() {
    visionFrame = null;
    visionResult = null;
    const canvas = document.getElementById("vision-preview");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    canvas.hidden = true;
    document.getElementById("vision-text").hidden = true;
    document.getElementById("vision-text").textContent = "";
    document.getElementById("vision-analyze").disabled = true;
    document.getElementById("vision-attach").disabled = true;
    document.getElementById("vision-discard").disabled = true;
    document.getElementById("vision-meta").textContent = "Capture discarded — nothing retained";
    document.getElementById("guidance-demo").disabled = true;
    await command("vision_discard", {});
    await refresh();
  }

  async function analyzeVision() {
    if (!visionFrame) {
      showError("Capture a frame first.");
      return;
    }
    try {
      const image_base64 = await blobToBase64(visionFrame.blob);
      const result = await api("/api/v1/vision/analyze", {
        method: "POST",
        body: JSON.stringify({
          content_type: visionFrame.contentType,
          image_base64,
          prompt: "Locate a useful control for guidance; return brief text only.",
        }),
      });
      if (!result.available) {
        visionResult = null;
        document.getElementById("vision-attach").disabled = true;
        document.getElementById("guidance-demo").disabled = true;
        document.getElementById("vision-text").hidden = false;
        document.getElementById("vision-text").textContent = result.message || "Unavailable";
        showError(result.message || "Local vision unavailable");
      } else {
        visionResult = { text: result.text, provenance: result.provenance };
        document.getElementById("vision-text").hidden = false;
        document.getElementById("vision-text").textContent = result.text;
        document.getElementById("vision-attach").disabled = false;
        document.getElementById("guidance-demo").disabled = false;
        showError("");
      }
      await refresh();
    } catch (err) {
      showError(err.message || String(err));
    }
  }

  async function attachVision() {
    if (!visionResult) {
      showError("Analyze a capture before attaching.");
      return;
    }
    const taskId = document.getElementById("focus-task").value;
    if (!taskId) {
      showError("Select a task to attach vision evidence.");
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
      showError(err.message || String(err));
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

    for (const day of renderDays) {
      const col = document.createElement("div");
      col.className = "day-col";
      col.dataset.date = day;
      if (day === focusDate) col.classList.add("focus-day");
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
        const y = ev.clientY - rect.top + document.getElementById("timeline-scroll").scrollTop;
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
    const days = (planner && planner.days) || [focusDate];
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

    // Keep morning hours above the fold on desktop.
    const scroll = document.getElementById("timeline-scroll");
    if (scroll && !scroll.dataset.scrolled) {
      scroll.scrollTop = 7 * HOUR_H;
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
        ? `<span class="provenance provenance-mobile_capture">mobile_capture</span>`
        : "") +
      (allDay ? "" : `<div class="resize-handle" data-resize="1"></div>`);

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

  async function refresh() {
    planner = await api(`/api/v1/planner?date=${encodeURIComponent(focusDate)}&view=${encodeURIComponent(view)}`);
    document.getElementById("mode-banner").textContent = planner.label || "BIGGY WORKSPACE";
    renderHeading();
    renderMiniCal();
    renderProjects();
    renderInbox();
    renderBrief();
    renderCanvas();
    renderHealth();
  }

  function shiftFocus(days) {
    const d = parseLocal(`${focusDate}T12:00:00`);
    d.setDate(d.getDate() + days);
    focusDate = isoDate(d);
  }

  async function unlock() {
    const value = passwordInput.value.trim();
    if (!value) {
      showError(mode === "setup_required" ? "Choose an owner password." : "Enter the owner password.");
      return;
    }
    const path = mode === "setup_required" ? "/api/v1/session/setup" : "/api/v1/session/login";
    try {
      await api(path, { method: "POST", body: JSON.stringify({ password: value }) });
      passwordInput.value = "";
      await refresh();
      showApp();
      showError("");
      // showApp already applied allowlisted ?panel= when present; otherwise focus capture.
      if (!window.BiggyCockpitPanel || !window.BiggyCockpitPanel.resolveCockpitPanelParam(window.location.search)) {
        const captureTitle = document.getElementById("capture-title");
        if (captureTitle) captureTitle.focus();
      }
    } catch (err) {
      showError(err.message || String(err));
    }
  }

  async function logout() {
    try {
      await api("/api/v1/session/logout", { method: "POST", body: JSON.stringify({}) });
    } catch (err) {
      showError(err.message || String(err));
      return;
    }
    showAuth("login_required");
    showError("");
  }

  submitBtn.addEventListener("click", unlock);
  passwordInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") unlock();
  });
  logoutBtn.addEventListener("click", logout);

  document.getElementById("nav-prev").addEventListener("click", async () => {
    shiftFocus(view === "week" ? -7 : -1);
    await refresh();
  });
  document.getElementById("nav-next").addEventListener("click", async () => {
    shiftFocus(view === "week" ? 7 : 1);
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

  for (const id of ["filter-open", "filter-done", "filter-capture"]) {
    document.getElementById(id).addEventListener("change", () => {
      renderInbox();
      renderCanvas();
    });
  }

  document.getElementById("command-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const value = document.getElementById("command-input").value.trim();
    queryFilter = value;
    renderInbox();
    renderCanvas();
    if (!value) return;
    const aiBtn = document.getElementById("ai-command-btn");
    if (aiBtn.disabled) {
      showError("AI command unavailable — no approved local inference route configured.");
      return;
    }
    try {
      const result = await command("ai_assist", { prompt: value });
      if (!result.available) {
        showError(result.message || "AI unavailable");
      } else {
        showError("");
      }
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  document.getElementById("capture-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    const title = String(fd.get("title") || "").trim();
    if (!title) {
      showError("Capture text is required.");
      return;
    }
    try {
      await api("/api/v1/capture", {
        method: "POST",
        body: JSON.stringify({ title }),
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
    const due = fd.get("due_on") || focusDate;
    const start = `${due}T09:00:00`;
    const end = `${due}T10:00:00`;
    const body = {
      title: fd.get("title"),
      priority: fd.get("priority"),
      due_on: due || null,
      project_id: fd.get("project_id") || null,
      scheduled_start: start,
      scheduled_end: end,
      all_day: false,
    };
    try {
      await api("/api/v1/tasks", { method: "POST", body: JSON.stringify(body) });
      ev.target.reset();
      document.getElementById("task-due").value = focusDate;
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
  document.getElementById("vision-attach").addEventListener("click", attachVision);
  document.getElementById("vision-discard").addEventListener("click", discardVision);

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

  armPhysicalCancel();

  (async () => {
    try {
      const probe = await api("/api/v1/session");
      if (probe.state === "authenticated") {
        await refresh();
        showApp();
        showError("");
        return;
      }
      showAuth(probe.state === "setup_required" ? "setup_required" : "login_required");
    } catch (err) {
      showAuth("login_required");
      showError(err.message || String(err));
    }
  })();
})();
