/* One read-only Cognitive Core subscription shared by the native Skills and Brain modules. */
(() => {
  "use strict";
  if (window.BiggyBrainLearning) return;
  const HASH = /^[a-f0-9]{64}$/;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let receipt = null,
    failure = "Loading staging evidence…",
    selectedSkill = null;
  let active = false,
    dead = false,
    generation = 0,
    controller = null;
  let pollTimer = 0,
    expiryTimer = 0,
    requestTimer = 0,
    backoff = 1000;
  let brainReadout = null,
    subjectKey = null,
    visual = null,
    manual = false;
  const seen = new Map();
  let evidenceCollapsed = false;
  const node = (tag, text, attrs = {}) => {
    const result = document.createElement(tag);
    result.textContent = text;
    Object.entries(attrs).forEach(([key, value]) =>
      result.setAttribute(key, value),
    );
    return result;
  };
  const skillsVisible = () =>
    !document.hidden &&
    document.getElementById("panelSkills")?.classList.contains("active") ===
      true;
  function brainOnScreen() {
    return (
      !document.hidden &&
      !!window.BiggyNeuralBrain?.stats() &&
      !!document.querySelector("[data-brain-layers]:not([hidden])")
    );
  }
  function brainHost() {
    const panel = document.getElementById("biggyPetPanel");
    const layers = panel?.querySelector('[aria-label="Neural Brain layers"]');
    return panel &&
      !panel.hidden &&
      layers &&
      !layers.hidden &&
      !document.hidden
      ? panel
      : null;
  }
  function mountBrain() {
    const panel = document.getElementById("biggyPetPanel");
    const pathways = panel?.querySelector('[aria-label="Neural pathway test"]');
    if (!pathways) return;
    if (!brainReadout?.isConnected) {
      brainReadout = node("section", "", {
        id: "biggyBrainLearningReadout",
        "aria-label": "Cognitive Core learning",
        "aria-live": "polite",
      });
      Object.assign(brainReadout.style, {
        font: "14px/1.45 system-ui, sans-serif",
        overflowWrap: "anywhere",
        margin: "12px 0",
        color: "var(--text, #d7e4e6)",
      });
      pathways.before(brainReadout);
      renderBrain();
    }
    const hidden = !brainHost();
    if (brainReadout.hidden !== hidden) brainReadout.hidden = hidden;
  }
  function skillEvent(skillId) {
    return receipt?.latest.find(
      (event) => event.skill_id === skillId && event.current_subject === true,
    );
  }
  function aggregateText() {
    const a = receipt.aggregate;
    return `${a.outcomes} counted: ${a.verdicts.PASS} PASS / ${a.verdicts.FAIL} FAIL / ${a.verdicts.UNKNOWN} UNKNOWN. ${a.history_not_counted} historical excluded.`;
  }
  function latestText(event) {
    if (!event) return "Current immutable exercise evidence unavailable.";
    return `${event.exercise_id} · ${event.verdict} · #${event.sequence} · ${event.timestamp}. ${event.learned_summary || ""}`;
  }
  function evidenceBody(skill) {
    const body = node("div", "", { "data-cognitive-detail": skill.skill_id });
    body.style.overflowWrap = "anywhere";
    body.append(
      node(
        "p",
        `${skill.level} in STAGING · ${skill.passes} PASS / ${skill.fails} FAIL / ${skill.unknown} UNKNOWN. Governance failures: ${skill.governance_failures}.`,
      ),
    );
    const event = skillEvent(skill.skill_id);
    body.append(
      node("h3", "Latest actual lesson"),
      node("p", latestText(event)),
    );
    if (event) {
      body.append(node("p", event.learned_behavior));
      const list = node("dl", "");
      for (const [label, value] of [
        ["Outcome", event.outcome_id],
        ["Event", event.event_id],
        ["Evidence SHA-256", event.evidence_sha256],
        ["Event SHA-256", event.event_sha256],
        ["Manifest SHA-256", event.manifest_sha256],
        ["Execution", event.execution_outcome],
        ["Producer verification", event.independent_verification],
        ["Training", event.training_acceptance],
      ])
        list.append(node("dt", label), node("dd", String(value)));
      body.append(list);
    }
    body.append(
      node(
        "p",
        "Read-only producer staging qualification and immutable record integrity. Trace verification and owner screen acceptance remain separate. These records do not grant action authority.",
      ),
    );
    return body;
  }
  function renderBrain() {
    if (!brainReadout) return;
    const signature = receipt
      ? JSON.stringify([
          receipt.subject,
          receipt.aggregate,
          receipt.skills,
          receipt.latest,
        ])
      : failure;
    if (brainReadout.dataset.signature === signature) return;
    const oldDetails = brainReadout.querySelector("details");
    const opened = oldDetails?.open === true,
      scroll = oldDetails?.querySelector("div")?.scrollTop || 0;
    brainReadout.dataset.signature = signature;
    brainReadout.replaceChildren(node("strong", "Learning · STAGING"));
    if (!receipt) {
      const message = node("p", failure);
      Object.assign(message.style, { fontSize: "14px", lineHeight: "1.45" });
      brainReadout.append(message);
      return;
    }
    const event = [...receipt.latest]
      .reverse()
      .find((item) => item.current_subject === true);
    const skill = receipt.skills.find(
      (item) => item.skill_id === event?.skill_id,
    );
    brainReadout.append(
      node(
        "p",
        skill
          ? `${skill.name} · ${event.verdict} · #${event.sequence}. ${event.learned_summary || "Latest staging exercise recorded."}`
          : "Current immutable lesson unavailable.",
      ),
      node("p", aggregateText()),
    );
    const details = node("details", ""),
      summary = node(
        "summary",
        `${receipt.skills.length} staging skills and evidence`,
      ),
      content = node("div", "");
    Object.assign(content.style, { maxHeight: "220px", overflowY: "auto" });
    for (const row of receipt.skills) {
      content.append(node("h4", row.name), evidenceBody(row));
    }
    details.append(summary, content);
    details.open = opened;
    brainReadout.append(details);
    content.scrollTop = scroll;
    brainReadout
      .querySelectorAll("p, summary, h4, dt, dd")
      .forEach((element) =>
        Object.assign(element.style, { fontSize: "14px", lineHeight: "1.45" }),
      );
  }
  function renderSkills(box, query = "") {
    const old = box.querySelector('[data-cognitive-category="evidence"]');
    const signature = JSON.stringify([
      receipt?.subject,
      receipt?.skills,
      receipt?.latest,
      failure,
      query,
      evidenceCollapsed,
    ]);
    if (old?.dataset.signature === signature) return;
    const focused = old?.contains(document.activeElement)
      ? document.activeElement?.dataset.evidenceSkill
      : null;
    const focusedHeader =
      old?.querySelector(".skills-cat-header") === document.activeElement;
    const scroll = box.scrollTop;
    const section = node("div", "", {
      class: "skills-category",
      "data-cognitive-category": "evidence",
    });
    section.dataset.signature = signature;
    const header = node(
      "div",
      `Evidence${receipt ? ` (${receipt.skills.length} staging skills)` : ""} · read-only`,
      { class: "skills-cat-header" },
    );
    header.setAttribute("role", "button");
    header.tabIndex = 0;
    header.setAttribute("aria-expanded", String(!evidenceCollapsed));
    const toggle = () => {
      evidenceCollapsed = !evidenceCollapsed;
      renderSkills(box, query);
    };
    header.addEventListener("click", toggle);
    header.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        toggle();
      }
    });
    section.append(header);
    if (!receipt)
      section.append(
        node("div", failure, { class: "skill-desc", role: "status" }),
      );
    else {
      const rows = receipt.skills.filter((skill) =>
        `${skill.name} ${skill.skill_id} Evidence STAGING ${skillEvent(skill.skill_id)?.exercise_id || ""}`
          .toLowerCase()
          .includes(query.toLowerCase()),
      );
      for (const skill of rows) {
        const row = node("div", "", {
          class:
            "skill-item" + (selectedSkill === skill.skill_id ? " active" : ""),
          "data-evidence-skill": skill.skill_id,
          role: "button",
          tabindex: "0",
        });
        row.append(
          node("span", skill.name, { class: "skill-name" }),
          node(
            "span",
            `${skill.level} · ${skill.passes} PASS / ${skill.fails} FAIL / ${skill.unknown} UNKNOWN · read-only`,
            { class: "skill-desc" },
          ),
        );
        const open = () => window.openEvidenceSkill?.(skill.skill_id, row);
        row.addEventListener("click", open);
        row.addEventListener("keydown", (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            open();
          }
        });
        section.append(row);
      }
      if (!rows.length)
        section.append(
          node("div", "No matching staging evidence.", { class: "skill-desc" }),
        );
    }
    for (const child of [...section.children].slice(1))
      child.hidden = evidenceCollapsed;
    if (old) old.replaceWith(section);
    else box.prepend(section);
    box.scrollTop = scroll;
    if (focusedHeader) header.focus({ preventScroll: true });
    if (focused)
      section
        .querySelector(`[data-evidence-skill="${CSS.escape(focused)}"]`)
        ?.focus({ preventScroll: true });
  }
  function selectSkill(id) {
    selectedSkill = id;
    renderDetail();
  }
  function renderDetail() {
    if (!selectedSkill) return;
    const title = document.getElementById("skillDetailTitle"),
      body = document.getElementById("skillDetailBody"),
      empty = document.getElementById("skillDetailEmpty");
    if (!body || !title) return;
    const row = receipt?.skills.find(
      (skill) => skill.skill_id === selectedSkill,
    );
    const signature = JSON.stringify([
      selectedSkill,
      receipt?.subject,
      row,
      skillEvent(selectedSkill),
      failure,
    ]);
    if (
      body.dataset.evidenceSignature === signature &&
      body.querySelector("[data-cognitive-detail]")
    )
      return;
    body.dataset.evidenceSignature = signature;
    const scroll = body.scrollTop;
    title.textContent = row
      ? `${row.name} · Evidence · STAGING`
      : "Evidence · STAGING";
    const content = node("div", "", {
      class: "main-view-content skill-detail-content",
    });
    content.append(
      row ? evidenceBody(row) : node("p", failure, { role: "status" }),
    );
    body.replaceChildren(content);
    body.scrollTop = scroll;
    body.style.display = "";
    if (empty) empty.style.display = "none";
  }
  function notify() {
    renderBrain();
    if (skillsVisible()) {
      const box = document.getElementById("skillsList");
      if (box)
        renderSkills(box, document.getElementById("skillsSearch")?.value || "");
      renderDetail();
    }
  }
  function validate(r) {
    const now = Date.now() / 1000;
    if (
      !r ||
      r.schema !== "biggy.brain.cognitive-projection.v1" ||
      r.scope !== "STAGING" ||
      r.action_authority !== false ||
      r.qualification !== "producer_staging_only" ||
      !Number.isFinite(r.issued_at) ||
      !Number.isFinite(r.expires_at) ||
      r.issued_at > now + 1 ||
      r.expires_at <= now ||
      r.expires_at - r.issued_at > 15 ||
      !Array.isArray(r.skills) ||
      r.skills.length !== 15 ||
      new Set(r.skills.map((s) => s.skill_id)).size !== 15 ||
      !Array.isArray(r.latest) ||
      r.latest.length > 15 ||
      !Array.isArray(r.events) ||
      r.events.length > 64 ||
      Object.keys(r.subject || {}).length !== 3 ||
      !Object.values(r.subject || {}).every((h) => HASH.test(h))
    )
      throw Error("Projection refused");
    const levels = [
      "absent",
      "blocked",
      "attempted",
      "demonstrated",
      "reliable",
      "robust",
    ];
    for (const skill of r.skills)
      if (
        typeof skill.name !== "string" ||
        skill.name.length > 100 ||
        !levels.includes(skill.level) ||
        !["passes", "fails", "unknown", "governance_failures"].every(
          (k) => Number.isSafeInteger(skill[k]) && skill[k] >= 0,
        )
      )
        throw Error("Skills refused");
    if (
      !r.aggregate ||
      !["PASS", "FAIL", "UNKNOWN"].every(
        (k) =>
          Number.isSafeInteger(r.aggregate.verdicts?.[k]) &&
          r.aggregate.verdicts[k] >= 0,
      )
    )
      throw Error("Counts refused");
    for (const event of [...r.latest, ...r.events])
      if (
        event.anchor !== "notes" ||
        !["PASS", "FAIL", "UNKNOWN"].includes(event.verdict) ||
        ![
          event.event_sha256,
          event.evidence_sha256,
          event.manifest_sha256,
        ].every((h) => HASH.test(h)) ||
        typeof event.exercise_id !== "string" ||
        typeof event.learned_behavior !== "string"
      )
        throw Error("Evidence refused");
    return r;
  }
  function clearActivity() {
    if (visual) {
      window.BiggyNeuralBrain?.deactivate();
      visual = null;
    }
  }
  function cancel() {
    generation++;
    controller?.abort();
    controller = null;
    clearTimeout(pollTimer);
    clearTimeout(expiryTimer);
    clearTimeout(requestTimer);
    pollTimer = expiryTimer = requestTimer = 0;
    clearActivity();
  }
  async function refresh() {
    if (dead || !active || controller) return;
    clearTimeout(pollTimer);
    pollTimer = 0;
    const current = generation,
      abort = new AbortController();
    controller = abort;
    requestTimer = setTimeout(() => abort.abort(), 5000);
    try {
      const response = await fetch("/api/biggy/brain-learning", {
        credentials: "same-origin",
        cache: "no-store",
        redirect: "error",
        signal: abort.signal,
      });
      if (!response.ok || response.redirected || !response.body)
        throw Error("Source unavailable");
      const reader = response.body.getReader(),
        chunks = [];
      let size = 0;
      try {
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          size += value.byteLength;
          if (size > 65536) throw Error("Response bound");
          chunks.push(value);
        }
      } finally {
        await reader.cancel();
      }
      const raw = new Uint8Array(size);
      let offset = 0;
      for (const part of chunks) {
        raw.set(part, offset);
        offset += part.byteLength;
      }
      const result = validate(
        JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw)),
      );
      if (current !== generation || !active || dead) return;
      const subject = JSON.stringify(result.subject);
      if (subject !== subjectKey) {
        seen.clear();
        clearActivity();
        subjectKey = subject;
      }
      receipt = result;
      failure = "";
      backoff = 1000;
      notify();
      const event = [...result.events]
        .reverse()
        .find(
          (e) =>
            e.live_activity === true &&
            e.current_subject === true &&
            e.archive === false &&
            !seen.has(e.event_id),
        );
      if (
        event &&
        brainOnScreen() &&
        !manual &&
        !reduced.matches &&
        window.BiggyNeuralBrain?.activate("notes", {
          title: "Cognitive staging evidence",
          note: "Immutable record integrity",
          text: latestText(event),
          sticky: true,
        })
      ) {
        visual = event.event_id;
        seen.set(event.event_id, event.event_sha256);
        if (seen.size > 256) seen.delete(seen.keys().next().value);
      }
      clearTimeout(expiryTimer);
      expiryTimer = setTimeout(
        () => {
          if (current === generation) {
            receipt = null;
            failure = "Evidence expired · awaiting current source.";
            clearActivity();
            notify();
          }
        },
        Math.max(1, result.expires_at * 1000 - Date.now()),
      );
      pollTimer = setTimeout(refresh, 10000);
    } catch (_) {
      if (current === generation && active && !dead) {
        receipt = null;
        failure = "Evidence unavailable or refused. Retrying…";
        clearActivity();
        notify();
        backoff = Math.min(30000, backoff * 2);
        pollTimer = setTimeout(refresh, backoff);
      }
    } finally {
      clearTimeout(requestTimer);
      abort.abort();
      if (controller === abort) controller = null;
    }
  }
  function sync() {
    if (dead) return;
    mountBrain();
    const next = !!brainHost() || brainOnScreen() || skillsVisible();
    if (next !== active) {
      active = next;
      cancel();
      receipt = null;
      failure = next
        ? "Loading staging evidence…"
        : "Evidence paused while module is hidden.";
      notify();
      if (next) void refresh();
    }
  }
  function onChange(event) {
    if (event.target.id === "biggyBrainTopic") manual = true;
  }
  function onClick(event) {
    if (event.target.closest('[aria-label="Neural pathway test"] button'))
      manual = true;
  }
  function suspend() {
    active = false;
    cancel();
    receipt = null;
    failure = "Evidence suspended.";
    notify();
  }
  function teardown() {
    dead = true;
    suspend();
    observer.disconnect();
    brainReadout?.remove();
    document.removeEventListener("visibilitychange", sync);
    document.removeEventListener("change", onChange);
    document.removeEventListener("click", onClick);
    window.removeEventListener("pagehide", suspend);
    window.removeEventListener("pageshow", sync);
    reduced.removeEventListener("change", onReduced);
  }
  function onReduced() {
    if (reduced.matches) clearActivity();
  }
  const observer = new MutationObserver(sync);
  observer.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["hidden", "class"],
  });
  document.addEventListener("visibilitychange", sync);
  document.addEventListener("change", onChange);
  document.addEventListener("click", onClick);
  window.addEventListener("pagehide", suspend);
  window.addEventListener("pageshow", sync);
  reduced.addEventListener("change", onReduced);
  window.BiggyBrainLearning = Object.freeze({
    refresh,
    sync,
    teardown,
    renderSkills,
    selectSkill,
    leaveSkillDetail: () => {
      selectedSkill = null;
    },
  });
  sync();
})();
