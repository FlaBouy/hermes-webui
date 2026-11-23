/* Optional read-only fleet status. Existing fleet controls and fallback stay owned by Biggy. */
(() => {
  'use strict';
  if (window.__fleetNatsStatusLoaded) return;
  window.__fleetNatsStatusLoaded = true;
  const base = '/api/biggy/fleet-nats/';
  let panel, button, list, notice, connection, refresh, abandon, stream, timer, recoveryToken = null, recoveryBusy = false, recoveryReadRequired = false, pending = null, open = false, lastSnapshotAt = 0;
  const el = (tag, text) => { const node = document.createElement(tag); if (text) node.textContent = text; return node; };
  const profile = () => typeof S === 'undefined' ? '' : String(S.activeProfile || S.session?.profile || '');
  function closeStream() { if (stream) stream.close(); stream = null; clearTimeout(timer); }
  function showError(text) { if (notice) { notice.textContent = text; notice.hidden = !text; } }
  function admissionRefusal(value) {
    const messages = {
      existing_backend_authentication_required: 'Fleet checks require an authenticated owner session. Local GUI access alone does not authorize them. Sign in through your configured Biggy authentication method.',
      existing_owner_csrf_required: 'Fleet check session verification failed. Return to your authenticated Biggy page before checking again.',
      finite_status_request_required: 'Fleet check request was refused. No new check was started.'
    };
    return value && messages[value.error] || '';
  }
  function showAdmissionRefusal(value) {
    const message = admissionRefusal(value);
    if (!message) return false;
    showError(message);
    if (value.error !== 'finite_status_request_required') refresh.disabled = true;
    return true;
  }
  function ageText(row) {
    if (!row || !Number.isFinite(row.age_ms) || row.age_ms < 0) return 'Time unknown';
    const seconds = Math.floor(row.age_ms / 1000);
    if (seconds < 60) return `${seconds}s ago`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
    return `${Math.floor(seconds / 86400)}d ago`;
  }
  function responseText(row) {
    if (!row || !Number.isFinite(row.elapsed_ms) || row.elapsed_ms < 0) return '—';
    return row.elapsed_ms < 1000 ? `${Math.round(row.elapsed_ms)} ms` : `${(row.elapsed_ms / 1000).toFixed(1)} s`;
  }
  function reasonText(row) {
    const reasons = {
      receipt_time_outside_request: 'Clock mismatch', completion_timeout: 'Completion overdue',
      nats_connection_unavailable: 'NATS unavailable', worker_heartbeat_unavailable: 'No heartbeat',
      no_recent_worker_heartbeat: 'No recent heartbeat',
      unknown_correlation_no_io: 'Original check record missing', retained_ssh_report_missing: 'Original NAS report missing',
      existing_ssh_authorization_or_host_unavailable: 'SSH unavailable', ssh_report_timeout: 'SSH timeout',
      ssh_report_invalid_or_unavailable: 'Report unavailable', storage_or_service_health_failed: 'NAS health issue',
      REJECTED: 'Request refused', FAILED: 'Worker reported failure', TIMED_OUT: 'Timed out', CANCELLED: 'Cancelled'
    };
    if (row.report && row.report.unhealthy_services > 0) return `${row.report.unhealthy_services} unhealthy service${row.report.unhealthy_services === 1 ? '' : 's'}`;
    if (row.report && row.report.pools_online < row.report.pool_count) return 'Storage pool needs attention';
    return reasons[row.reason] || (row.reason ? 'Needs review' : '');
  }
  function render(value) {
    if (!list || !value || value.schema !== 'biggy.fleet-nats.status.v1') return;
    if (Number.isFinite(value.snapshot_at)) { if (value.snapshot_at < lastSnapshotAt) return; lastSnapshotAt = value.snapshot_at; }
    // Keep original request identity and owner recovery fences unchanged.
    if (pending && value.request_id !== pending && !value.owner_recovery_hold) {
      if (value.unknown_hold && value.request_id) pending = value.request_id;
      else return;
    }
    list.replaceChildren();
    for (const machine of value.machines || []) {
      const row = (value.observations || []).find(item => item.role === machine.id);
      const included = (value.request_roles || []).includes(machine.id);
      const nats = machine.transport === 'nats';
      const fresh = row && row.state === 'completed' && row.freshness === 'recent' && (!nats || row.acknowledged === true);
      let status = value.running && included ? 'Checking…' : value.unknown_hold && included ? 'Unconfirmed' : value.request_id && value.request_roles && !included ? 'Outside last check' : 'No saved result';
      let state = 'unknown', detail = '';
      if (machine.transport === 'unsupported') status = 'Not commissioned';
      else if (row) {
        if (fresh) { status = nats ? 'Verified' : 'NAS report OK'; state = 'verified'; }
        else if (row.state === 'completed') { status = nats ? 'Last check passed' : 'Last report OK'; state = 'stale'; }
        else if (row.state === 'unavailable') {
          status = machine.expected_offline ? 'Offline expected' : 'Unavailable';
          state = machine.expected_offline ? 'expected' : 'attention';
        } else if (row.state === 'failed') { status = 'Check failed'; state = 'attention'; }
        else if (row.state === 'unsupported') status = 'Not commissioned';
        else { status = row.acknowledged ? 'ACK only' : 'Unconfirmed'; state = 'attention'; }
        const age = ageText(row);
        detail = row.state === 'completed' ? `${age}${fresh ? '' : ' · stale'}` :
          machine.expected_offline && row.state === 'unavailable' ? 'Laptop may be asleep' : reasonText(row) || (row.acknowledged ? 'Completion missing' : 'Trace previous check');
      }
      const item = el('li'); item.dataset.machine = machine.id; item.dataset.state = state;
      const name = el('div'); name.className = 'fleet-status-machine'; name.append(el('strong', machine.label || machine.id));
      if (machine.id === 'PLATO') name.append(el('small', 'NAS · SSH'));
      const result = el('div'); result.className = 'fleet-status-result'; result.append(el('span', status));
      if (detail) result.append(el('small', detail));
      const timing = el('small', responseText(row)); timing.className = 'fleet-status-timing'; timing.setAttribute('aria-label', 'Status retrieval time');
      item.append(name, result, timing); list.append(item);
    }
    if (value.request_id && (value.unknown_hold || !pending || pending === value.request_id)) pending = value.request_id;
    refresh.disabled = recoveryBusy || recoveryReadRequired || value.running === true || value.owner_recovery_hold === true || (value.can_refresh === false && value.can_trace !== true);
    refresh.textContent = value.unknown_hold ? 'Trace previous check' : 'Check fleet now';
    refresh.dataset.mode = value.unknown_hold ? 'trace' : 'refresh';
    recoveryToken = value.recovery_token || null;
    abandon.hidden = !(value.can_abandon_unknown === true && value.unknown_hold === true &&
      !value.owner_recovery_hold && value.request_id === pending && typeof recoveryToken === 'string' && /^[a-f0-9]{64}$/.test(recoveryToken));
    abandon.disabled = recoveryBusy || recoveryReadRequired || value.running === true;
    showError(value.running ? 'Reading status…' : value.unknown_hold ? 'Previous check incomplete. Trace it before checking again.' : '');
    if (value.state === 'abandoned_unknown') showError('Previous check closed with outcome unknown. Check fleet now starts a separate check.');
    else if (value.unknown_hold && !abandon.hidden) showError('Previous outcome is unconfirmed. Trace it, or close it without claiming success.');
    if (recoveryReadRequired) showError('Recovery response lost. Reopen this panel to read the saved decision.');
    if (value.owner_recovery_hold) showError('Unresolved check in another session. Resolve it there.');
    if (value.inventory_state === 'unavailable') showError('Fleet registry unavailable. New checks held.');
    if (value.state === 'disabled') showError('Live status unavailable.');
    if (!value.running && !value.unknown_hold) pending = null;
  }
  async function read() {
    try {
      const response = await fetch(base + 'status', { credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(8000) });
      const value = await response.json();
      if (!response.ok) { if (!showAdmissionRefusal(value)) showError('Status unavailable.'); return false; }
      if (value.schema !== 'biggy.fleet-nats.status.v1' || (Number.isFinite(value.snapshot_at) && value.snapshot_at < lastSnapshotAt)) return false;
      recoveryReadRequired = false;
      render(value); return true;
    } catch (_) { showError('Status unavailable.'); return false; }
  }
  function connect() {
    closeStream();
    if (!open || document.hidden || profile() !== 'biggy') return;
    stream = new EventSource(base + 'events', { withCredentials: true });
    stream.addEventListener('fleet_status', event => { try { render(JSON.parse(event.data)); } catch (_) { showError('Unverified response.'); } });
    stream.onopen = () => { connection.textContent = ''; connection.hidden = true; };
    stream.onerror = () => { connection.textContent = 'Results feed disconnected.'; connection.hidden = false; };
  }
  async function check() {
    if (refresh.disabled || profile() !== 'biggy') return;
    const mode = refresh.dataset.mode === 'trace' || pending ? 'trace' : 'refresh';
    const requestId = pending || crypto.randomUUID(); pending = requestId;
    refresh.disabled = true; abandon.disabled = true; recoveryToken = null; showError('Reading status…');
    try {
      const response = await fetch(base + 'refresh', { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || '' },
        body: JSON.stringify({ request_id: requestId, mode }), signal: AbortSignal.timeout(10000) });
      const value = await response.json();
      if (!response.ok) {
        if (value.schema === 'biggy.fleet-nats.rejection.v1' && value.admitted === false && value.request_id === requestId) {
          pending = null; refresh.textContent = 'Check fleet now'; refresh.dataset.mode = 'refresh'; refresh.disabled = false;
          if (!showAdmissionRefusal(value)) showError('Check refused. Verify your session.');
        } else if (value.schema === 'biggy.fleet-nats.status.v1') render(value);
        else { showError('Outcome unconfirmed. Trace previous check.'); refresh.disabled = false; }
        return;
      }
      render(value);
    } catch (_) {
      showError('Response lost. Trace previous check.');
      refresh.textContent = 'Trace previous check'; refresh.dataset.mode = 'trace'; refresh.disabled = false;
    }
  }
  async function closeUnknown() {
    if (abandon.disabled || abandon.hidden || !pending || !recoveryToken || profile() !== 'biggy') return;
    if (!window.confirm('Close the previous check with its outcome still unknown? Its evidence stays saved and it will never be replayed. A separate check will require another click.')) return;
    const requestId = pending, token = recoveryToken;
    recoveryBusy = true; abandon.disabled = true; refresh.disabled = true;
    try {
      const response = await fetch(base + 'refresh', { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || '' },
        body: JSON.stringify({ request_id: requestId, mode: 'abandon_unknown', recovery_token: token }),
        signal: AbortSignal.timeout(10000) });
      const value = await response.json();
      recoveryBusy = false;
      if (value.schema === 'biggy.fleet-nats.status.v1' && value.request_id === requestId) render(value);
      else { await read(); if (!showAdmissionRefusal(value)) showError('Recovery was not confirmed. Review the saved check before continuing.'); }
    } catch (_) {
      // A lost decision response is never permission to start or replay a check.
      recoveryBusy = false; recoveryReadRequired = true;
      refresh.disabled = true; abandon.disabled = true;
      showError('Recovery response lost. Reopen this panel to read the saved decision.');
    }
  }
  async function showStatus(){open=true;panel.hidden=false;button.setAttribute('aria-expanded','true');panel.focus();if(await read())if(open)connect();}
  function hideStatus(){open=false;if(panel)panel.hidden=true;if(button)button.setAttribute('aria-expanded','false');closeStream();button?.focus();}
  (window.BiggyOperationsViews ||= {}).nats=Object.freeze({open:guard=>{if(!guard()||profile()!=='biggy'||!button||!panel)throw Error('nats_unavailable');return showStatus();},close:guard=>{if(!guard()||profile()!=='biggy')throw Error('nats_unavailable');hideStatus();}});
  function mount() {
    const controls = document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
    if (!controls || profile() !== 'biggy') { if (button) button.hidden = true; if (panel) panel.hidden = true; open = false; closeStream(); return; }
    if (!button) {
      button = el('button', 'NATS status'); button.type = 'button'; button.id = 'fleetNatsStatusToggle';
      button.className = 'biggy-settings-session-control'; button.setAttribute('aria-expanded', 'false');
      button.setAttribute('aria-controls', 'fleetNatsStatusPanel');
      button.addEventListener('click', () => { if(open)hideStatus();else void showStatus(); });
      panel = el('section'); panel.id = 'fleetNatsStatusPanel'; panel.hidden = true;
      panel.setAttribute('aria-label', 'Registered fleet communications status'); panel.tabIndex = -1;
      panel.append(el('h2', 'Fleet status')); list = el('ul'); panel.append(list);
      notice = el('p'); notice.hidden = true; notice.setAttribute('aria-live', 'polite'); panel.append(notice);
      connection = el('small'); connection.hidden = true; panel.append(connection);
      refresh = el('button', 'Check fleet now'); refresh.className = 'biggy-settings-session-control'; refresh.type = 'button'; refresh.id = 'fleetNatsStatusRefresh'; refresh.addEventListener('click', check); panel.append(refresh);
      abandon = el('button', 'Close unresolved check'); abandon.type = 'button'; abandon.id = 'fleetNatsStatusAbandon'; abandon.className = 'biggy-settings-session-control'; abandon.hidden = true; abandon.addEventListener('click', closeUnknown);
      const close = el('button', 'Close'); close.className = 'biggy-settings-session-control'; close.type = 'button'; close.addEventListener('click', hideStatus); panel.append(close);
      const actions = el('div'); actions.className = 'fleet-status-actions'; actions.append(refresh, abandon, close); panel.insertBefore(actions, list);
      panel.addEventListener('keydown', event => { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close.click(); } });
      document.body.append(panel);
      const style = el('style'); style.textContent = '#fleetNatsStatusPanel{box-sizing:border-box;position:fixed;z-index:2200;right:16px;top:100px;width:min(480px,calc(100vw - 32px));max-height:calc(100dvh - 116px);overflow:hidden;display:flex;flex-direction:column;min-width:0;padding:16px;border:1px solid #577080;border-radius:12px;background:#17232b;color:#edf4f7;box-shadow:0 10px 30px #0008;font:13px/1.35 ui-sans-serif,system-ui,sans-serif}#fleetNatsStatusPanel[hidden],#fleetNatsStatusPanel [hidden]{display:none!important}#fleetNatsStatusPanel h2{margin:0 0 10px;font-size:18px}#fleetNatsStatusPanel ul{list-style:none;margin:4px 0 0;padding:0;min-height:0;overflow-y:auto;overflow-x:hidden}#fleetNatsStatusPanel li{display:grid;grid-template-columns:92px minmax(0,1fr) 54px;gap:8px;align-items:center;min-width:0;min-height:54px;padding:8px 0;box-sizing:border-box;border-top:1px solid #57708055}#fleetNatsStatusPanel li>div{min-width:0;overflow-wrap:anywhere}#fleetNatsStatusPanel strong{display:block;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}#fleetNatsStatusPanel small{display:block;color:#a9bdca;font-size:11px;line-height:1.35}#fleetNatsStatusPanel .fleet-status-timing{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}#fleetNatsStatusPanel [data-state=verified] .fleet-status-result>span{color:#86c08b}#fleetNatsStatusPanel [data-state=attention] .fleet-status-result>span{color:#e0b15d}#fleetNatsStatusPanel p{margin:10px 0 0;font-size:12px;color:#e0b15d;overflow-wrap:anywhere}#fleetNatsStatusPanel button{margin:0 7px 0 0;font:inherit}#fleetNatsStatusPanel button:disabled{opacity:.55;cursor:default}#fleetNatsStatusPanel .fleet-status-actions{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px;flex-shrink:0}#fleetNatsStatusPanel .fleet-status-actions button{margin:0}@media(max-width:420px){#fleetNatsStatusPanel{padding:12px}#fleetNatsStatusPanel li{grid-template-columns:92px minmax(0,1fr) 46px;gap:6px;min-height:54px}#fleetNatsStatusPanel .fleet-status-result>span{font-size:12px}}'; document.head.append(style);
    }
    button.hidden = false;
    if (button.parentNode !== controls) controls.append(button);
  }
  const observer = new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(mount, 200); });
  observer.observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('visibilitychange', async () => { if (document.hidden) closeStream(); else if (open && await read()) connect(); });
  window.addEventListener('pagehide', closeStream);
  const main = document.querySelector('main.main');
  if (main) new MutationObserver(() => {
    if (open && !main.classList.contains('showing-settings')) {
      open = false; panel.hidden = true; button.setAttribute('aria-expanded', 'false'); closeStream();
    }
  }).observe(main, { attributes: true, attributeFilter: ['class'] });
  mount();
})();
