/* Standalone read-only view. No auto-mount, fetch, config, tool invocation or router.
 * readCatalog must be supplied by the existing server-validated Core final path.
 * UI receipt correlation supplements, never replaces, server/Core validation.
 */
(function (global) {
  'use strict';
  const sha = /^[a-f0-9]{64}$/;
  const ident = /^(mcp-server|mcp-tool|app|core-source)-[a-f0-9]{64}$/;
  const labels = {mcp_servers:'MCP servers',mcp_tools:'Known MCP tools',apps:'Installed apps',core_sources:'Core source adapters',
    installed_extension_metadata:'Installed app metadata',configured_server_metadata:'Configured server metadata',
    already_known_tool_parameter_types:'Known tool parameter types',declared_core_source_operations:'Declared Core read operations'};
  function requireValue(ok) { if (!ok) throw new Error('No matching retained Core catalog result.'); }
  function packetFromCoreFinal(result, expected) {
    const p = result && (result.evidence || result.source_packet);
    const a = result && result.core_admission_receipt;
    const d = result && result.core_source_disposition_receipt;
    const e = result && result.core_source_result_receipt;
    const f = result && result.core_disposition_receipt;
    const child = result && result.interpretation_receipt;
    requireValue(p && a && d && e && f && child && typeof p.complete === 'boolean');
    const rid = expected.request_id, sid = expected.session_id;
    requireValue(result.request_id === rid && result.session_id === sid && p.request_id === rid && p.session_id === sid);
    requireValue(p.schema === 'core.tool-catalog-read.v1' && p.namespace === 'tool_catalog'
      && p.inventory_scope === 'already_known_runtime_only' && p.execution_supported === false
      && sha.test(p.core_capabilities_hash));
    const operation = result.operation_id, hash = result.source_packet_hash;
    requireValue(typeof operation === 'string' && operation.length > 0 && sha.test(hash));
    requireValue([a,d,e,f].every(r => r.request_id === rid && r.session_id === sid && r.operation_id === operation));
    requireValue(p.operation_id === operation && d.status === 'SOURCE_REQUESTED'
      && d.source_request && d.source_request.namespace === 'tool_catalog');
    requireValue(e.phase === 'source_result' && e.status === 'EVIDENCE_READY' && e.source_packet_hash === hash);
    requireValue(f.phase === 'final_disposition' && f.decision_kind === 'source_answer'
      && f.status === (p.complete ? 'COMPLETED' : 'PARTIAL_EVIDENCE')
      && f.final_answer === p.complete && f.answer_scope === 'qualified_tool_catalog_metadata_only'
      && f.source_packet_hash === hash);
    requireValue(child.parent_request_id === rid && child.request_id && child.request_id !== rid
      && child.session_id === sid && child.source_packet_hash === hash);
    requireValue(Array.isArray(p.rows) && p.rows.length <= 100
      && ['available','partial','unavailable','stale'].includes(p.availability)
      && Array.isArray(p.coverage) && Array.isArray(p.gaps));
    const seen = new Set();
    for (const row of p.rows) {
      requireValue(row && ident.test(row.id) && !seen.has(row.id) && sha.test(row.record_revision)
        && typeof row.name === 'string' && row.name.length <= 160 && row.execution_supported === false
        && ['app','mcp_server','mcp_tool','core_source'].includes(row.catalog_kind)
        && ['installed','declared','disabled','unknown','last_known_active','invalid','configured','stale'].includes(row.availability));
      seen.add(row.id);
    }
    return p;
  }

  function createView(root, options = {}) {
    if (!root || !root.ownerDocument) throw new Error('Armory view needs an owned root.');
    const doc = root.ownerDocument;
    const make = (tag, text, cls) => {
      const node = doc.createElement(tag);
      if (text !== undefined) node.textContent = text;
      if (cls) node.className = cls;
      return node;
    };
    const host = make('section'); host.setAttribute('aria-label', 'Tool Armory catalog');
    const title = make('h2', 'Tool Armory · known inventory');
    const explanation = make('p', 'Read-only catalog metadata. No tool, connection or installation runs here.');
    const status = make('p', 'Core catalog source connection pending.'); status.setAttribute('role', 'status');
    const browse = make('button', 'Browse known apps and tools', 'biggy-fleet-machine'); browse.type = 'button';
    const filter = make('input'); filter.type = 'search'; filter.placeholder = 'Filter known catalog'; filter.setAttribute('aria-label', 'Filter known catalog');
    const list = make('div'); list.setAttribute('aria-label', 'Known catalog items');
    const detail = make('section'); detail.setAttribute('aria-label', 'Selected catalog item');
    const coverage = make('p');
    const custom = make('button', 'Add custom tool — unavailable', 'biggy-fleet-machine'); custom.type = 'button'; custom.disabled = true;
    custom.title = 'Credential, installation and mutation contracts are not connected.';
    host.append(title, explanation, status, browse, filter, coverage, list, detail, custom);
    root.append(host);
    let generation = 0, disposed = false, rows = [], displayedSession = null, blocked = false, busy = false, pendingFinal = null;
    const connected = typeof options.readCatalog === 'function' && typeof options.sessionId === 'function';
    browse.disabled = !connected;
    filter.disabled = !connected;

    function showRows() {
      list.replaceChildren();
      if (displayedSession && options.sessionId() !== displayedSession) { clearForSessionChange(); return; }
      const query = filter.value.trim().toLowerCase();
      for (const row of rows.filter(r => (r.name + ' ' + r.catalog_kind).toLowerCase().includes(query))) {
        const button = make('button', row.name + ' · ' + row.availability, 'biggy-project-review-card');
        button.type = 'button'; button.dataset.catalogId = row.id;
        button.disabled = busy || blocked;
        button.addEventListener('click', () => read({namespace:'tool_catalog', operation:'detail', catalog_id:row.id, expected_revision:row.record_revision}));
        list.append(button);
      }
    }
    function renderPacket(packet, selection, sid) {
        status.textContent = packet.availability === 'available'
          ? (packet.rows.length ? 'Known metadata only; connection and execution readiness are not verified.' : 'The qualified known inventory is empty.')
          : 'Catalog ' + packet.availability + '. Missing or stale sources are not an empty inventory.';
        coverage.textContent = 'Observed ' + packet.source_observed_at + ' · ' + packet.coverage.map(c => (labels[c.section] || c.section) + ': ' + c.state).join(' · ');
        if (selection.operation === 'list') { displayedSession = sid; rows = packet.rows; detail.replaceChildren(); showRows(); }
        else {
          requireValue(packet.rows.length === 1 && packet.rows[0].id === selection.catalog_id
            && packet.rows[0].record_revision === selection.expected_revision);
          const row = packet.rows[0];
          detail.replaceChildren(make('h3', row.name), make('p', row.catalog_kind + ' · ' + row.availability),
            make('p', 'Capabilities: ' + (row.capability_coverage || []).map(c => labels[c] || c).join(', ')));
          if (Array.isArray(row.operations)) detail.append(make('p', 'Declared operations: ' + row.operations.join(', ')));
          if (Array.isArray(row.parameters)) {
            const params = make('ul');
            for (const param of row.parameters) params.append(make('li', param.name + ': ' + param.type + (param.required ? ' (required)' : '')));
            detail.append(params);
          }
        }
    }
    async function read(selection) {
      if (!connected || disposed || blocked || busy || pendingFinal) return;
      const stamp = ++generation;
      const sid = options.sessionId();
      if (typeof sid !== 'string' || !sid) { status.textContent = 'Select an active Biggy conversation first.'; return; }
      if (selection.operation === 'detail' && displayedSession !== sid) { clearForSessionChange(); return; }
      const requestId = (options.requestId || (() => global.crypto.randomUUID()))();
      const expected = {request_id:requestId, session_id:sid};
      busy = true;
      for (const button of list.querySelectorAll('button')) button.disabled = true;
      status.textContent = 'Waiting for the existing Core catalog read…'; browse.disabled = true;
      try {
        let result = await options.readCatalog(selection, expected);
        if (result && result.pending === true && !disposed && stamp === generation && options.sessionId() === sid) {
          status.textContent = 'Catalog request remains unresolved in Core. Nothing was resent.';
          for (const button of list.querySelectorAll('button')) button.disabled = true;
          result = await new Promise(resolve => { pendingFinal = {resolve, expected}; });
        }
        if (disposed || stamp !== generation) return;
        if (options.sessionId() !== sid) { clearForSessionChange(); return; }
        const packet = packetFromCoreFinal(result, expected);
        renderPacket(packet, selection, sid);
      } catch (_) {
        if (!disposed && stamp === generation) {
          blocked = true;
          status.textContent = 'No verified current catalog result. This request was not replayed; use the existing conversation recovery controls.';
          rows = []; list.replaceChildren(); detail.replaceChildren(); coverage.textContent = '';
        }
      } finally {
        if (!disposed && stamp === generation) {
          busy = false; browse.disabled = blocked;
          for (const button of list.querySelectorAll('button')) button.disabled = blocked;
        }
      }
    }
    function clearForSessionChange() {
      generation++; rows = []; displayedSession = null; blocked = false; busy = false;
      if (pendingFinal) { pendingFinal.resolve(null); pendingFinal = null; }
      list.replaceChildren(); detail.replaceChildren(); coverage.textContent = '';
      status.textContent = 'Conversation changed. Browse the catalog again in the active scope.';
      browse.disabled = !connected;
    }
    browse.addEventListener('click', () => read({namespace:'tool_catalog', operation:'list', limit:100}));
    filter.addEventListener('input', showRows);
    return {element:host, browse, filter, status, list, detail, clearForSessionChange,
      retainedVersion() { return generation; },
      hydrateRetainedFinal(result, expected, selection, version) {
        if (disposed || busy || pendingFinal || version !== generation || options.sessionId() !== expected.session_id) return false;
        let packet;
        try { packet = packetFromCoreFinal(result, expected); }
        catch (_) { return false; }
        if (selection.operation === 'detail' && (packet.rows.length !== 1
            || packet.rows[0].id !== selection.catalog_id || packet.rows[0].record_revision !== selection.expected_revision)) return false;
        blocked = false;
        renderPacket(packet, selection, expected.session_id);
        browse.disabled = !connected;
        for (const button of list.querySelectorAll('button')) button.disabled = false;
        return true;
      },
      acceptRetainedFinal(result) {
        if (!pendingFinal || disposed || options.sessionId() !== pendingFinal.expected.session_id) return false;
        try { packetFromCoreFinal(result, pendingFinal.expected); } catch (_) { return false; }
        const pending = pendingFinal; pendingFinal = null; pending.resolve(result); return true;
      },
      dispose() { disposed = true; generation++; if (pendingFinal) pendingFinal.resolve(null); pendingFinal = null; host.remove(); }};
  }
  const api = Object.freeze({createView, packetFromCoreFinal});
  if (typeof module !== 'undefined') module.exports = api;
  if (global) global.BiggyToolArmoryView = api;
})(typeof window !== 'undefined' ? window : globalThis);
