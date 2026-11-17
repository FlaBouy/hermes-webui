(function () {
  'use strict';
  const root = document.getElementById('agent-operations');
  const el = id => root.querySelector('#' + id);
  const show = value => value === null || value === undefined || value === '' ? 'Unknown / unverified' :
    typeof value === 'object' ? JSON.stringify(value) : String(value);
  let snapshot = null, selected = null, busy = false, workPacket = null;
  function node(tag, value, css) {
    const n = document.createElement(tag); if (value !== undefined) n.textContent = show(value);
    if (css) n.className = css; return n;
  }

  const today = () => new Intl.DateTimeFormat('en-CA',{timeZone:'America/Chicago',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
  function workHost() {try {const host=window.parent;return host.location.origin===location.origin?host:null;} catch (_) {return null;}}
  async function reviewWork(row, trigger) {
    try {
      const {mountWorkReview}=await import('/static/daily-work-review.js?v=planner-actions-20261025');
      const review=mountWorkReview({dialog:root,packet:workPacket,row,trigger,onSaved:()=>loadWork()});
      review.close.textContent='Back to Agent Operations';
      const host=workHost();
      if(!host?.biggyWorkspaceDiscuss || !host?.biggyWorkspaceTaskReviewContext){review.send.disabled=true;review.send.title='Biggy discussion requires the original signed-in conversation. Owner disposition below remains separate.';}
      if(!host?.__HERMES_CONFIG__?.csrfToken){review.save.disabled=true;review.save.title='Open Agent Operations inside the signed-in Biggy app to save an owner disposition. No permissions were changed.';}
    } catch(error) {el('work-status').textContent=error.message;}
  }
  async function originalWork(row, trigger) {
    const host=workHost();trigger.disabled=true;
    try {
      if(!host || typeof host.__biggyOpenBriefKanbanTask!=='function')throw Error('Original Kanban navigation is unavailable here. Use Review / decide to record a source-bound owner disposition; no work was changed.');
      const context=host.biggyWorkspaceTaskReviewContext?.();
      if(context?.profile!=='biggy'||!context.session_id)throw Error('Choose the original Biggy conversation before opening the task.');
      const result=await host.__biggyOpenBriefKanbanTask({profile:'biggy',namespace:row.namespace,account_id:row.source_reference.account_id,record_id:row.record_id,board:row.board,title:row.title});
      if(result?.opened!==true)throw Error(result?.message||'The original task did not open. No changes were made.');
      el('work-status').textContent='Opened original task '+row.record_id+'. No source change submitted by Agent Operations.';
    }catch(error){el('work-status').textContent=error.message;}finally{trigger.disabled=false;}
  }
  function renderWork() {
    const list=el('backlog');list.replaceChildren();if(!workPacket)return;
    const query=el('work-search').value.trim().toLowerCase(),filter=el('work-filter').value;
    const rows=workPacket.rows.filter(row=>(filter==='all'||(filter==='held'?row.held:row.needs_review||row.namespace==='scheduled_job'&&!row.held))&&JSON.stringify([row.title,row.record_id,row.description]).toLowerCase().includes(query));
    el('work-count').textContent='Outstanding tasks / reviews · '+workPacket.rows.length;
    for(const row of rows){
      const card=node('article',undefined,'worker');card.dataset.workSourceKey=row.source_id;
      card.append(node('strong',row.title),node('span',row.held?'Held':row.namespace==='scheduled_job'?'Needs attention':'Source report','status'),node('p',row.namespace+' / '+row.record_id+' · source '+show(row.source_status)+' · revision '+show(row.revision??null)),node('p','Source updated '+show(row.source_updated_at)+' · read '+show(row.source_observed_at)));
      if(row.description)card.append(node('p',row.description));
      for(const point of row.review_points||[])card.append(node('p',point.text));
      if(row.owner_decision)card.append(node('p',(row.owner_decision_current?'Owner decision: ':'Earlier decision — source changed: ')+show(row.owner_decision.decision)+(row.owner_decision.note?' · '+row.owner_decision.note:'')));
      const actions=node('div',undefined,'actions'),review=node('button','Review / decide');review.type='button';review.onclick=()=>reviewWork(row,review);actions.append(review);
      if(row.namespace==='hermes_kanban'){const original=node('button','Open original task');original.type='button';original.onclick=()=>originalWork(row,original);actions.append(original);}
      const refs=node('details');refs.append(node('summary','Exact source reference'),node('pre',JSON.stringify({source_reference:row.source_reference,source_version:row.source_version,source_url:row.source_url,owner_decision_current:row.owner_decision_current},null,2)));
      card.append(actions,refs);list.append(card);
    }
    if(!rows.length)list.append(node('p','No matching source rows.','empty'));
  }
  async function loadWork(signal) {
    el('work-status').textContent='Reading existing Daily Planner sources…';
    try {
      const day=today(),response=await fetch('/api/biggy/pa/daily-goal?'+new URLSearchParams({date:day,view:'work'}),{credentials:'same-origin',cache:'no-store',signal});
      if(!response.ok)throw Error('Planner source read failed ('+response.status+'). Existing owner authentication is required; no new access was added.');
      const {qualifyWork}=await import('/static/daily-work.js?v=planner-work-20261024');
      workPacket=qualifyWork(await response.json(),day);renderWork();
      el('work-status').textContent='Read '+show(workPacket.observed_at)+' · '+(workPacket.state==='partial'?'Partial coverage: '+(workPacket.coverage?.gaps||[]).join(', '):workPacket.state==='unavailable'?'Source snapshot unavailable.':'Existing source identities and holds retained.')+' Captured ideas remain in Planner. Owner decisions do not start or complete source work.';
    }catch(error){el('work-status').textContent=(error.name==='AbortError'?'Planner source read timed out.':error.message)+(workPacket?' Previous rows remain dated.':' No empty backlog was inferred.');}
  }

  function inspect(task) {
    selected = task;
    const detail = el('details'); detail.replaceChildren(); const dl = node('dl');
    for (const [name, value] of [['Task', task.task_id], ['Revision', task.revision],
      ['Canonical state', task.state], ['Display state', task.display_state], ['Worker mapping', task.worker_id],
      ['Native task', task.native_task_id], ['Native run', task.native_run_id], ['Job key', task.job_key],
      ['Lease until', task.lease_until], ['Heartbeat', task.heartbeat_at], ['Progress', task.progress],
      ['Execution observation', task.execution_observation], ['Cancellation', task.cancellation_observation],
      ['Last event', task.timestamp], ['Retained uncertain IDs', task.uncertain_request_ids]]) {
      dl.append(node('dt', name), node('dd', value));
    }
    detail.append(dl, node('h3', 'Source evidence references'), node('pre', JSON.stringify(task.evidence_refs || [], null, 2)),
      node('h3', 'Native execution evidence'), node('pre', JSON.stringify(task.native_evidence_refs ?? null, null, 2)),
      node('h3', 'Recovery history'), node('pre', JSON.stringify(task.recovery_history ?? null, null, 2)),
      node('p', 'Evidence references are retained by Coordination. This registry does not independently certify their contents.'));
    el('trace').disabled = false; el('proposal').textContent = '';
  }
  function render(data) {
    if (!data || data.schema !== 'agent-operations.live.v1' || data.authority !== 'observations_only' ||
        !Array.isArray(data.tasks) || !Array.isArray(data.workers) || !Array.isArray(data.providers)) {
      throw new Error('Source schema is unqualified. Previous observations remain dated.');
    }
    const filter = el('provider').value;
    snapshot = data; selected = null; el('trace').disabled = true;
    el('proposal').textContent = ''; el('details').replaceChildren(node('p', 'Select an assignment to inspect its evidence and retained operation IDs.'));
    el('connection').textContent = data.lifecycle.available ? 'LIVE READS · CONTROLS UNQUALIFIED' : 'LIFECYCLE UNAVAILABLE';
    el('source').textContent = 'Read at ' + show(data.observed_at) + ' · task source ' + show(data.lifecycle.observed_at) +
      ' · ' + (data.lifecycle.truncated ? 'Task list truncated' : data.tasks.length + ' canonical tasks');
    el('error').textContent = (data.source_errors || []).join(' ');
    const tasks = el('tasks'); tasks.replaceChildren();
    for (const t of data.tasks) {
      const b = node('button', undefined, 'worker');
      b.append(node('strong', t.task_id), node('span', t.state, 'status'),
        node('p', 'Revision ' + show(t.revision) + ' · display ' + show(t.display_state)),
        node('p', 'Uncertain operation IDs: ' + (Array.isArray(t.uncertain_request_ids) ?
          (t.uncertain_request_ids.length ? t.uncertain_request_ids.join(', ') : 'None recorded') : 'Unknown / unverified')));
      b.addEventListener('click', () => inspect(t)); tasks.append(b);
    }
    if (!data.tasks.length) tasks.append(node('p', data.lifecycle.available ? 'No canonical coordination assignments are recorded.' :
      'Canonical assignments are unavailable. No task rows inferred.', 'empty'));
    const workers = el('workers'); workers.replaceChildren();
    const groups = new Map();
    for (const w of data.workers.filter(w => filter === 'all' || w.provider === filter)) {
      const identity = [w.provider, String(w.host).toLowerCase(), w.worker_id].join('|');
      if (!groups.has(identity)) groups.set(identity, []);
      groups.get(identity).push(w);
    }
    for (const observations of groups.values()) {
      const w = observations[0];
      const observationLabel = {worker_report_only:'Worker report', tracking_only:'Tracking record', unknown:'Unknown'};
      const freshnessLabel = {fresh_report:'Recent report', stale_or_clock_mismatch:'Stale report or clock mismatch',
        unknown_timestamp:'Unknown timestamp', unavailable:'Unavailable', fresh_tracking_read:'Current tracking read'};
      const providerLabel = (data.providers.find(p => p.provider === w.provider) || {}).label || w.provider;
      const card = node('article', undefined, 'worker');
      card.append(node('strong', w.worker_id), node('span', observationLabel[w.execution_observation] || 'Unknown', 'status'),
        node('p', show(w.host) + ' · ' + show(providerLabel) + ' · ' + show(w.native_state)),
        node('p', 'Observed ' + show(w.observed_at) + ' · ' + show(freshnessLabel[w.freshness] || 'Unknown')),
        node('p', w.note));
      if (observations.length > 1) card.append(node('p', observations.length + ' tracking observations for this worker; individual card evidence is retained below.'));
      const details = node('details'); details.append(node('summary', 'Evidence and permissions'),
        node('pre', JSON.stringify(observations.map(w => ({qualification:w.qualification, permissions:w.permissions, capabilities:w.capabilities,
          card_id:w.card_id || null, native_task_id:w.native_task_id, job_key:w.job_key, cancellation:w.cancellation,
          evidence_class:w.evidence_class, source:w.source_reference, source_sha256:w.source_sha256})), null, 2)));
      card.append(details); workers.append(card);
    }
    if (!workers.children.length) workers.append(node('p', 'No worker observations for this provider.', 'empty'));
    const providers = el('providers'); providers.replaceChildren();
    for (const p of data.providers.filter(p => filter === 'all' || p.provider === filter)) {
      const card = node('article', undefined, 'provider-card');
      card.append(node('h3', p.label), node('p', 'Evidence: ' + p.evidence), node('p', p.gap),
        node('p', 'Dispatch unavailable · cancellation ' + p.cancellation)); providers.append(card);
    }
  }
  async function refresh() {
    if (busy) return;
    busy = true; el('refresh').disabled = true;
    const controller = new AbortController(); const timer = setTimeout(() => controller.abort(), 25000);
    const workRead = loadWork(controller.signal);
    try {
      const response = await fetch('/api/biggy/agent-operations/snapshot', {credentials:'same-origin', cache:'no-store', signal:controller.signal});
      if (!response.ok) throw new Error(response.status === 401 || response.status === 403 ?
        'Sign in to Biggy with the existing owner account, then refresh.' : 'Observation source unavailable. Previous observations remain dated.');
      const data = await response.json();
      if (!snapshot) for (const p of data.providers || []) {
        const option = node('option', p.label); option.value = p.provider; el('provider').append(option);
      }
      render(data);
    } catch (error) {
      selected = null; el('trace').disabled = true; el('proposal').textContent = '';
      el('connection').textContent = snapshot ? 'UNAVAILABLE · PREVIOUS READ MAY BE STALE' : 'OBSERVATIONS UNAVAILABLE';
      if (!snapshot) el('source').textContent = 'No current observation read is available.';
      el('error').textContent = error.name === 'AbortError' ? 'Observation read timed out. No operation submitted.' : error.message;
    } finally {await workRead; clearTimeout(timer); busy = false; el('refresh').disabled = false;}
  }
  el('refresh').addEventListener('click', refresh);
  el('provider').addEventListener('change', () => {if (snapshot) render(snapshot);});
  el('trace').addEventListener('click', () => {
    const reason = el('reason').value.trim();
    if (!selected || !reason) {el('error').textContent = 'Select a current assignment and enter a reason.'; return;}
    el('proposal').textContent = JSON.stringify({schema:'agent-operations.recovery-proposal.v1',
      proposal_id:'review-' + crypto.randomUUID(), task_id:selected.task_id, expected_task_revision:selected.revision,
      retained_operation_ids:Array.isArray(selected.uncertain_request_ids) ? selected.uncertain_request_ids : null, action:'trace_existing', reason,
      source_sha256:snapshot.lifecycle.source_sha256, observed_at:snapshot.observed_at,
      execution:'unperformed_requires_authoritative_owner_disposition', auto_retry:false}, null, 2);
  });
  el('work-search').addEventListener('input',renderWork);
  el('work-filter').addEventListener('change',renderWork);
  refresh();
})();
