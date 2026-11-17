/* Optional read-only fleet status. Existing fleet controls and fallback stay owned by Biggy. */
(() => {
  'use strict';
  if (window.__fleetNatsStatusLoaded) return;
  window.__fleetNatsStatusLoaded = true;
  const base = '/api/biggy/fleet-nats/';
  let panel, button, list, notice, connection, refresh, stream, timer, pending = null, open = false, lastSnapshotAt = 0;
  const el = (tag, text) => { const node = document.createElement(tag); if (text) node.textContent = text; return node; };
  const profile = () => typeof S === 'undefined' ? '' : String(S.activeProfile || S.session?.profile || '');
  function closeStream() { if (stream) stream.close(); stream = null; clearTimeout(timer); }
  function showError(text) { if (notice) notice.textContent = text; }
  function render(value) {
    if (!list || !value || value.schema !== 'biggy.fleet-nats.status.v1') return;
    if (Number.isFinite(value.snapshot_at)) { if (value.snapshot_at < lastSnapshotAt) return; lastSnapshotAt = value.snapshot_at; }
    // An older idle/event response cannot clear a UUID whose POST response was
    // lost. Only that same retained batch or an explicit owner hold may replace it.
    if (pending && value.request_id !== pending && !value.owner_recovery_hold) {
      if (value.unknown_hold && value.request_id) pending = value.request_id;
      else return;
    }
    list.replaceChildren();
    for (const machine of value.machines || []) {
      const role = machine.id;
      const row = (value.observations || []).find(item => item.role === role);
      const item = el('li'); item.dataset.machine = role;
      const nats = machine.transport === 'nats';
      const fresh = row && row.state === 'completed' && row.freshness === 'recent' && (!nats || row.acknowledged === true);
      const included = (value.request_roles || []).includes(role);
      let status = value.running && included ? 'Check in progress' : value.unknown_hold && included ? 'Previous check outcome unverified' : value.request_id && value.request_roles ? 'Not included in the saved check' : value.unknown_hold ? 'No verified result in the saved response' : 'No saved check result';
      if (machine.transport === 'unsupported') status = 'Uncommissioned · no authorized check route';
      else if (row) {
        if (fresh) status = nats ? 'ACK + completion received' : 'Storage/service report received';
        else if (row.state === 'completed') status = 'Last check completed · result now stale';
        else if (row.state === 'unavailable') status = machine.expected_offline ? 'Unavailable · laptop may be offline' : 'Communications unavailable';
        else if (row.state === 'failed') status = 'Check failed';
        else if (row.state === 'unsupported') status = 'Uncommissioned · no authorized check route';
        else status = row.acknowledged ? 'ACK received · completion unconfirmed' : 'Outcome unknown · trace original request';
      }
      item.append(el('strong', machine.label || role), el('span', ` · ${status}`));
      item.append(el('small', machine.purpose || ''), el('small', `${machine.transport === 'ssh' ? 'Authenticated SSH' : nats ? 'NATS' : 'No commissioned transport'} · ${role}`));
      if (row) {
        if (row.correlation_id) item.append(el('small', `Check ${row.correlation_id}`));
        if (nats) {
          item.append(el('small', `${row.sender || '?'} → ${row.recipient || '?'} · ACK ${row.acknowledged ? row.ack_created_at || 'received' : 'not received'}`));
          item.append(el('small', `Completion ${row.receipt_created_at || 'not received'}${row.receipt_message_id ? ` · ${row.receipt_message_id}` : ''}`));
        }
        if (row.report) item.append(el('small', `${row.report.pools_online}/${row.report.pool_count} pools ONLINE · ${row.report.service_count} running services · ${row.report.unhealthy_services} unhealthy`));
        if (row.reason) item.append(el('small', `Detail: ${row.reason}`));
        if (row.heartbeat_at) item.append(el('small', `Last worker heartbeat ${row.heartbeat_at}`));
        const sourceTime = row.receipt_created_at || row.checked_at;
        if (sourceTime) item.append(el('small', `Last result ${sourceTime}`));
        else if (Number.isFinite(value.request_issued_at)) item.append(el('small', `Check attempted ${new Date(value.request_issued_at * 1000).toISOString()}`));
        if (Number.isFinite(row.queried_at)) item.append(el('small', `Evidence read ${new Date(row.queried_at * 1000).toISOString()}`));
        if (Number.isFinite(row.elapsed_ms)) item.append(el('small', `Transport check ${Math.round(row.elapsed_ms)} ms${row.age_ms == null ? '' : ` · ${Math.round(row.age_ms / 1000)} seconds old`}`));
      }
      list.append(item);
    }
    if (value.request_id && (value.unknown_hold || !pending || pending === value.request_id)) pending = value.request_id;
    refresh.disabled = value.running === true || value.owner_recovery_hold === true || (value.can_refresh === false && value.can_trace !== true);
    refresh.textContent = value.unknown_hold ? 'Trace previous check' : 'Check fleet now';
    refresh.dataset.mode = value.unknown_hold ? 'trace' : 'refresh';
    const completed = (value.observations || []).filter(row => row.state === 'completed').length;
    notice.textContent = value.running ? 'Checking registered fleet machines…' : value.unknown_hold ? `Previous check ${value.request_id || '(identity unavailable)'}: ${completed} verified result${completed === 1 ? '' : 's'}; unresolved results are shown per machine. Trace that saved check before starting another.` : 'On-demand read-only checks. Laptop absence is shown per machine; it is not a fleet outage.';
    if (value.owner_recovery_hold) notice.textContent = 'An uncertain check belongs to another owner session. New checks are held; the operator must recover that original session and request. No new status request will be sent.';
    if (value.inventory_state === 'unavailable') notice.textContent = 'Fleet registry unavailable. New checks are held; retained results remain visible when available.';
    if (value.state === 'disabled') notice.textContent = 'Live status is unavailable. Use the existing fleet indicators.';
    if (!value.running && !value.unknown_hold) pending = null;
  }
  async function read() {
    try {
      const response = await fetch(base + 'status', { credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(8000) });
      const value = await response.json();
      if (!response.ok) { showError('Live status is unavailable. Existing fleet indicators remain available.'); return false; }
      render(value); return true;
    } catch (_) { showError('Status connection unavailable. Existing fleet indicators remain available.'); return false; }
  }
  function connect() {
    closeStream();
    if (!open || document.hidden || profile() !== 'biggy') return;
    stream = new EventSource(base + 'events', { withCredentials: true });
    stream.addEventListener('fleet_status', event => { try { render(JSON.parse(event.data)); } catch (_) { showError('Status response could not be verified.'); } });
    stream.onopen = () => { connection.textContent = 'Saved-result feed connected.'; };
    stream.onerror = () => { connection.textContent = 'Status connection interrupted; reconnecting to retained results.'; };
  }
  async function check() {
    if (refresh.disabled || profile() !== 'biggy') return;
    const mode = refresh.dataset.mode === 'trace' || pending ? 'trace' : 'refresh';
    const requestId = pending || crypto.randomUUID(); pending = requestId;
    refresh.disabled = true; showError('Checking registered fleet machines…');
    try {
      const response = await fetch(base + 'refresh', { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': window.__HERMES_CONFIG__?.csrfToken || '' },
        body: JSON.stringify({ request_id: requestId, mode }), signal: AbortSignal.timeout(10000) });
      const value = await response.json();
      if (!response.ok) {
        if (value.schema === 'biggy.fleet-nats.rejection.v1' && value.admitted === false && value.request_id === requestId) {
          pending = null; refresh.textContent = 'Check fleet now'; refresh.dataset.mode = 'refresh'; refresh.disabled = false;
          showError('The status request was refused before admission. Nothing was sent; check your owner session before trying again.');
        } else if (value.schema === 'biggy.fleet-nats.status.v1') render(value);
        else { showError('Status was not started or remains uncertain. Check the existing request; no automatic retry was sent.'); refresh.disabled = false; }
        return;
      }
      render(value);
    } catch (_) {
      showError('The response was lost. The original request is preserved; check it before starting another.');
      refresh.textContent = 'Trace previous check'; refresh.dataset.mode = 'trace'; refresh.disabled = false;
    }
  }
  function mount() {
    const controls = document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
    if (!controls || profile() !== 'biggy') { if (button) button.hidden = true; if (panel) panel.hidden = true; open = false; closeStream(); return; }
    if (!button) {
      button = el('button', 'NATS status'); button.type = 'button'; button.id = 'fleetNatsStatusToggle';
      button.className = 'biggy-settings-session-control'; button.setAttribute('aria-expanded', 'false');
      button.setAttribute('aria-controls', 'fleetNatsStatusPanel');
      button.addEventListener('click', async () => { open = !open; panel.hidden = !open; button.setAttribute('aria-expanded', String(open)); if (open) { panel.focus(); if (await read()) connect(); } else closeStream(); });
      panel = el('section'); panel.id = 'fleetNatsStatusPanel'; panel.hidden = true;
      panel.setAttribute('aria-label', 'Registered fleet communications status'); panel.tabIndex = -1;
      panel.append(el('h2', 'Fleet status')); list = el('ul'); panel.append(list);
      notice = el('p', 'On-demand read-only checks. Laptop absence is shown per machine; it is not a fleet outage.'); notice.setAttribute('aria-live', 'polite'); panel.append(notice);
      connection = el('small'); panel.append(connection);
      refresh = el('button', 'Check fleet now'); refresh.className = 'biggy-settings-session-control'; refresh.type = 'button'; refresh.id = 'fleetNatsStatusRefresh'; refresh.addEventListener('click', check); panel.append(refresh);
      const close = el('button', 'Close'); close.className = 'biggy-settings-session-control'; close.type = 'button'; close.addEventListener('click', () => { open = false; panel.hidden = true; button.setAttribute('aria-expanded', 'false'); closeStream(); button.focus(); }); panel.append(close);
      panel.insertBefore(refresh, list); panel.insertBefore(close, list);
      panel.addEventListener('keydown', event => { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close.click(); } });
      document.body.append(panel);
      const style = el('style'); style.textContent = '#fleetNatsStatusPanel{box-sizing:border-box;position:fixed;z-index:2200;right:16px;top:100px;width:min(480px,calc(100vw - 32px));max-height:70vh;overflow:auto;padding:18px;border:1px solid #577080;border-radius:12px;background:#17232b;color:#edf4f7;box-shadow:0 10px 30px #0008}#fleetNatsStatusPanel[hidden]{display:none}#fleetNatsStatusPanel h2{margin:0 0 12px;font-size:18px}#fleetNatsStatusPanel li{margin:12px 0}#fleetNatsStatusPanel small{display:block;overflow-wrap:anywhere;color:#c1d0d8;margin-top:5px}#fleetNatsStatusPanel button{margin:0 7px 8px 0;font:inherit}#fleetNatsStatusPanel button:disabled{opacity:.55;cursor:default}'; document.head.append(style);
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
