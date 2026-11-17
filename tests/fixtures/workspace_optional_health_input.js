// Captured public startup/probe structure; no user data.
(function(){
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

  // —— Today:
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
