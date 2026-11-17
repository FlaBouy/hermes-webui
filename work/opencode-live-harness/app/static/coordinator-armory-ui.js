/* Coordinator observations/review: uses the existing Biggy owner API/session. */
(function () {
  'use strict';
  const el = (tag, text) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; return n; };
  function mount(root, {api, onBack}) {
    let disposed = false, data = null, busy = false, frozenId = crypto.randomUUID(), uncertain = false;
    const controllers = new Set();
    if (!document.querySelector('link[data-coordinator-armory]')) {
      const css = el('link'); css.rel = 'stylesheet'; css.href = '/static/coordinator-armory.css?v=20261025-v2'; css.dataset.coordinatorArmory = 'true'; document.head.append(css);
    }
    root.classList.add('coordinator-armory');
    root.replaceChildren();
    const heading = el('h2', 'Chief Coordinator Armory');
    const status = el('p', 'Loading current sources…'); status.setAttribute('role', 'status');
    const back = el('button', 'Back to tools'); back.type = 'button'; back.onclick = onBack;
    const refresh = el('button', 'Refresh observations'); refresh.type = 'button';
    const top = el('div'); top.append(back, refresh);
    const overview = el('section'), forms = el('section'), sources = el('section'), skills = el('section'), result = el('pre');
    result.style.whiteSpace = 'pre-wrap'; result.style.overflowWrap = 'anywhere';
    root.append(top, heading, el('p', 'Inspect the fleet, prepare bounded work, check evidence and preserve continuity. Saved proposals do not dispatch work or change task status.'), status, overview, forms, sources, skills, result);
    async function request(operation, body) {
      const c = new AbortController(); controllers.add(c);
      try {
        const value = await api('/api/biggy/coordinator-armory/' + operation, {
          method: body ? 'POST' : 'GET', ...(body ? {body: JSON.stringify(body)} : {}),
          signal: c.signal, timeoutMs: 45000, retries: 0, redirect401: false, timeoutToast: false
        });
        if (!value || value.error) throw new Error(value?.error || 'Source unavailable.');
        return value;
      } finally { controllers.delete(c); }
    }
    function button(text, action) { const b = el('button', text); b.type = 'button'; b.onclick = action; return b; }
    function field(label, type = 'input') {
      const wrap = el('label', label); wrap.style.display = 'block'; wrap.style.margin = '12px 0';
      const node = el(type); node.style.display = 'block'; node.style.width = '100%'; node.style.maxWidth = '850px';
      node.setAttribute('aria-label', label);
      if (type === 'textarea') { node.rows = 4; node.maxLength = 16000; } else if (type === 'input') node.maxLength = 1000;
      wrap.append(node); return {wrap, node};
    }
    function details(title, value) { const box = el('details'); box.append(el('summary', title)); const pre = el('pre', typeof value === 'string' ? value : JSON.stringify(value, null, 2)); pre.style.whiteSpace = 'pre-wrap'; pre.style.overflowWrap = 'anywhere'; box.append(pre); return box; }
    async function perform(operation, body) {
      if (busy || disposed || uncertain) return;
      busy = true; save.disabled = true; status.textContent = 'Checking and saving…';
      try {
        const value = await request(operation, body);
        if (disposed) return;
        result.textContent = JSON.stringify(value, null, 2);
        frozenId = crypto.randomUUID(); status.textContent = 'Result recorded below. Review evidence and any limitations.';
        await load(false);
      } catch (error) {
        if (!disposed) { uncertain = true; status.textContent = 'Save outcome needs reconciliation. Refresh records before another save. Retained request ID: ' + frozenId + '. ' + error.message; }
      } finally { busy = false; if (!disposed) save.disabled = uncertain; }
    }
    const action = field('Action', 'select');
    for (const [value, name] of [['mission','Mission plan'],['worker-command','Worker command proposal'],['acceptance-review','Acceptance review'],['recovery','Recovery proposal'],['incident','Record an incident'],['checkpoint','Continuity checkpoint']]) {
      const o = el('option', name); o.value = value; action.node.append(o);
    }
    const task = field('Current coordination task', 'select'), objective = field('Objective or next action', 'textarea'), refs = field('Evidence or source references — one per line', 'textarea');
    const save = button('Save for review', () => {
      if (!objective.node.value.trim() || !refs.node.value.trim()) { status.textContent = 'Add an objective and source references.'; return; }
      const evidence = refs.node.value.split('\n').map(x => x.trim()).filter(Boolean), taskValue = task.node.value;
      const t = (data?.coordination_tasks || []).find(t => t.task_id === taskValue);
      let body, operation;
      if (action.node.value === 'checkpoint') {
        operation = 'checkpoint'; body = {id: frozenId, source_refs: evidence, unresolved: [objective.node.value], next_action: objective.node.value};
      } else if (!t) { status.textContent = 'Create or select a real coordination request in Workspace first.'; return; }
      else if (action.node.value === 'incident') {
        operation = 'incident'; body = {id: frozenId, task_id: t.task_id, revision: t.revision, evidence_refs: evidence, next_action: objective.node.value};
      } else {
        operation = 'proposal'; body = {proposal_id: frozenId, task_id: t.task_id, revision: t.revision, kind: action.node.value, evidence_refs: evidence, payload: {objective: objective.node.value}};
      }
      perform(operation, body);
    });
    const taskHelp = el('p');
    const updateSave = () => {save.disabled = busy || uncertain || (!data?.coordination_tasks.length && action.node.value !== 'checkpoint');};
    action.node.addEventListener('change', updateSave);
    save.disabled = true;
    const workspace = el('a', 'Open Workspace coordination'); workspace.href = '/biggy-workspace/'; workspace.target = '_blank'; workspace.rel = 'noopener';
    forms.append(el('h3', 'Prepare and record work'), taskHelp, workspace, action.wrap, task.wrap, objective.wrap, refs.wrap, save);
    const continuity = field('Continuity document', 'select');
    const read = button('Read current source', async () => {
      try { const value = await request('continuity?document=' + encodeURIComponent(continuity.node.value)); if (!disposed) result.textContent = value.excerpt + '\n\nSource: ' + value.source + '\nObserved: ' + value.observed_at + '\nTruncated: ' + value.truncated; }
      catch (e) { if (!disposed) status.textContent = e.message; }
    });
    sources.append(el('h3', 'Operational continuity'), continuity.wrap, read);
    const route = field('Communications destination', 'select');
    sources.append(el('h3', 'Communications routing'), route.wrap, button('Inspect existing route', async () => {
      try { const value = await request('route', {recipient: route.node.value, purpose: 'status'}); if (!disposed) result.textContent = JSON.stringify(value, null, 2); }
      catch (e) { if (!disposed) status.textContent = e.message; }
    }));
    const verifyBox = el('details'); verifyBox.append(el('summary', 'Verify returned evidence'));
    const original = field('Original report text', 'textarea'), claimedHash = field('Expected SHA256'), sourceRef = field('Source reference'), requestId = field('Original request ID'), receiptId = field('Receipt ID'), capture = field('Capture timestamp with timezone');
    for (const f of [original, claimedHash, sourceRef, requestId, receiptId, capture]) verifyBox.append(f.wrap);
    verifyBox.append(button('Check evidence integrity', async () => {
      const t = data?.coordination_tasks.find(t => t.task_id === task.node.value);
      if (!t) { status.textContent = 'Select the exact current coordination task first.'; return; }
      const bytes = new TextEncoder().encode(original.node.value); let binary = ''; for (const b of bytes) binary += String.fromCharCode(b);
      perform('verify', {task_id: t.task_id, revision: t.revision, artifact_base64: btoa(binary), receipt: {
        schema: 'armory.evidence.v1', task_id: t.task_id, revision: t.revision, sha256: claimedHash.node.value,
        captured_at: capture.node.value, source_ref: sourceRef.node.value, request_id: requestId.node.value, receipt_id: receiptId.node.value
      }});
    })); sources.append(verifyBox);
    const releaseBox = el('details'); releaseBox.append(el('summary', 'Compare release manifests'));
    const expected = field('Expected file hashes (JSON map)', 'textarea'), actual = field('Observed file hashes (JSON map)', 'textarea'), blockers = field('Unresolved blockers — one per line', 'textarea');
    const tests = field('Relevant tests passed', 'input'); tests.node.type = 'checkbox'; tests.node.style.width = 'auto';
    for (const f of [expected, actual, blockers, tests]) releaseBox.append(f.wrap);
    releaseBox.append(button('Review release evidence', () => {
      try { perform('release', {expected: JSON.parse(expected.node.value), actual: JSON.parse(actual.node.value), test_passed: tests.node.checked, blockers: blockers.node.value.split('\n').map(x => x.trim()).filter(Boolean)}); }
      catch (_) { status.textContent = 'Enter valid file/hash maps.'; }
    })); sources.append(releaseBox);
    async function load(showStatus = true) {
      try {
        const next = await request('overview'); if (disposed) return; data = next;
        overview.replaceChildren(el('h3', 'Current observations'));
        overview.append(el('p', 'Observed ' + new Date(next.observed_at).toLocaleString() + ' · ' + next.release));
        if (!next.coordination_available) overview.append(el('p', 'Coordination source unavailable. Task actions stay closed.'));
        const list = el('ul'); for (const w of next.workers) list.append(el('li', w.node + ': ' + w.observation + (w.reported_state ? ' · ' + w.reported_state : ''))); overview.append(list);
        overview.append(el('p', next.workspace_tasks === null ? 'Workspace task source unavailable.' : next.workspace_tasks.length + ' Workspace tasks observed.'));
        overview.append(details('Coordination brief and dependencies', {brief: next.brief, dependencies: next.dependencies}), details('Saved proposals, incidents and checkpoints', next.review_records), details('Coverage and source details', next));
        const currentTask = task.node.value; task.node.replaceChildren(); for (const t of next.coordination_tasks) {const o = el('option', t.task_id + ' · ' + t.state); o.value = t.task_id; task.node.append(o);} if (next.coordination_tasks.some(t => t.task_id === currentTask)) task.node.value = currentTask;
        taskHelp.textContent = next.coordination_tasks.length ? 'Select the exact request before preparing a proposal.' : 'No coordination requests are recorded yet. Create one through Chief coordination in Workspace. Continuity checkpoints and source inspection remain available.';
        updateSave();
        continuity.node.replaceChildren(); for (const [k, name] of Object.entries(next.continuity_documents)) {const o = el('option', name); o.value = k; continuity.node.append(o);}
        route.node.replaceChildren(); for (const k of Object.keys(next.registry.nodes)) {const o = el('option', k); o.value = k; route.node.append(o);}
        if (showStatus && !uncertain) status.textContent = 'Sources refreshed. Unknown and stale observations remain explicit.';
        if (uncertain) status.textContent = 'Refreshed records above. Retained request ID: ' + frozenId + '. Reopen Armory only after confirming its recorded outcome.';
      } catch (error) { if (!disposed) status.textContent = error.message + ' Existing drafts remain on this page.'; }
    }
    refresh.onclick = () => load();
    request('skills').then(value => {if (!disposed) {skills.append(el('h3', 'Coordinator skills')); for (const skill of value.skills) skills.append(details(skill.name, skill.text));}}).catch(e => {if (!disposed) skills.append(el('p', e.message));});
    load();
    return {dispose() {disposed = true; for (const c of controllers) c.abort(); controllers.clear(); root.classList.remove('coordinator-armory'); root.replaceChildren();}};
  }
  window.CoordinatorArmory = Object.freeze({mount});
})();
