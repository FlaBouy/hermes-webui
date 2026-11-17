"""Scoped served-Workspace startup extension; required session/planner gates stay.

Only known function anchors are transformed; unknown upstream versions retain
original behavior. No upstream file, provider, permission or scheduler changes.
"""
from urllib.parse import urlsplit

HEALTH_HELPER = "  let workspaceOptionalHealthFlight = null;\n  function runWorkspaceOptionalHealth() {\n    if (workspaceOptionalHealthFlight) return workspaceOptionalHealthFlight;\n    const frame = window.frameElement, expectedPlanner = planner;\n    const scopeKey = () => { try { return JSON.stringify(window.parent.biggyEmailReadScope?.() || null); } catch (_) { return null; } };\n    const expectedScope = scopeKey();\n    const alive = () => (!frame || frame.isConnected) && planner === expectedPlanner && scopeKey() === expectedScope;\n    const controller = new AbortController();\n    const current = () => alive() && !controller.signal.aborted;\n    const names = new Set(['local_inference','rag','argus']);\n    const pending = 'Checking readiness…';\n    if (planner?.health && Array.isArray(planner.health.integrations)) {\n      planner.health.integrations = planner.health.integrations.map(row => names.has(row.name) ? {...row,state:'unknown',last_verified_at:null,detail:pending} : row);\n      renderHealth();\n    }\n    const cancel = () => controller.abort();\n    window.addEventListener('pagehide', cancel, {once:true});\n    const timer = setTimeout(cancel, 8000);\n    workspaceOptionalHealthFlight = Promise.allSettled([\n      probeAiHealthOnce({signal:controller.signal,isCurrent:current}),\n      probeHermesIntegrationsOnce({signal:controller.signal,isCurrent:current})\n    ]).finally(() => {\n      clearTimeout(timer);window.removeEventListener('pagehide',cancel);\n      if (alive() && planner?.health && Array.isArray(planner.health.integrations)) {\n        planner.health.integrations = planner.health.integrations.map(row => names.has(row.name) && row.detail === pending ? {...row,state:'unavailable',last_verified_at:null,detail:controller.signal.aborted?'Readiness check timed out or closed.':'Readiness check unavailable.'} : row);\n        renderHealth();\n      }\n      workspaceOptionalHealthFlight = null;\n    });\n    return workspaceOptionalHealthFlight;\n  }\n\n"

def extend_workspace_open(handler, status, body, content_type):
    if (getattr(handler, 'command', None) != 'GET' or status != 200
            or urlsplit(getattr(handler, 'path', '')).path != '/biggy-workspace/static/app.js'
            or content_type.split(';', 1)[0].lower() not in ('text/javascript', 'application/javascript')):
        return body
    try: text = body.decode('utf-8')
    except UnicodeDecodeError: return body
    start = text.find('  let lastAiProbeAt = 0;')
    end = text.find('  // —— Today:', start)
    old = '        await refresh();\n        await probeAiHealthOnce();\n        await probeHermesIntegrationsOnce();\n        showApp();'
    if (start < 0 or end < 0 or text.count(old) != 1
            or text.count('  async function probeAiHealthOnce() {') != 1
            or text.count('  async function probeHermesIntegrationsOnce() {') != 1
            or 'runWorkspaceOptionalHealth' in text): return body
    block = text[start:end]
    required = ['const aiProbe = await api("/api/v1/ai");', 'const ragResp = await fetch(', 'const argusResp = await fetch(', 'if (ragResp.ok) {', 'if (argusResp.ok) {', 'const body = await ragResp.json().catch(() => ({}));', 'const body = await argusResp.json().catch(() => ({}));', '    planner.health.integrations = integrations;\n    renderHealth();']
    if any(block.count(anchor) != 1 for anchor in required): return body
    if block.count('headers: { Accept: "application/json" },') != 2: return body
    block = block.replace('async function probeAiHealthOnce() {', 'async function probeAiHealthOnce(options = {}) {\n    const expectedPlanner = planner;\n    const current = () => planner === expectedPlanner && (!options.isCurrent || options.isCurrent());')
    block = block.replace('const aiProbe = await api("/api/v1/ai");', 'if (!current()) return;\n      const aiProbe = await api("/api/v1/ai", {signal:options.signal});\n      if (!current()) return;')
    block = block.replace('async function probeHermesIntegrationsOnce() {', 'async function probeHermesIntegrationsOnce(options = {}) {\n    const expectedPlanner = planner;\n    const current = () => planner === expectedPlanner && (!options.isCurrent || options.isCurrent());')
    block = block.replace('const ragResp = await fetch(', 'if (!current()) return;\n      const ragResp = await fetch(')
    block = block.replace('const argusResp = await fetch(', 'if (!current()) return;\n      const argusResp = await fetch(')
    block = block.replace('headers: { Accept: "application/json" },', 'headers: { Accept: "application/json" }, signal: options.signal,')
    block = block.replace('if (ragResp.ok) {', 'if (!current()) return;\n      if (ragResp.ok) {')
    block = block.replace('if (argusResp.ok) {', 'if (!current()) return;\n      if (argusResp.ok) {')
    block = block.replace('const body = await ragResp.json().catch(() => ({}));', 'const body = await ragResp.json().catch(() => ({}));\n        if (!current()) return;')
    block = block.replace('const body = await argusResp.json().catch(() => ({}));', 'const body = await argusResp.json().catch(() => ({}));\n        if (!current()) return;')
    block = block.replace('    planner.health.integrations = integrations;\n    renderHealth();', '    if (!current()) return;\n    const hermesRows = integrations.filter(row => row.name === "rag" || row.name === "argus");\n    planner.health.integrations = planner.health.integrations.filter(row => row.name !== "rag" && row.name !== "argus").concat(hermesRows);\n    renderHealth();')
    text = text[:start] + HEALTH_HELPER + block + text[end:]
    text = text.replace(old, '        await refresh();\n        showApp();\n        void runWorkspaceOptionalHealth();', 1)
    return text.encode('utf-8')
