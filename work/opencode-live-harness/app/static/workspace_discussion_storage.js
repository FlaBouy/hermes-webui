/**
 * Session-scoped localStorage for Workspace ↔ Biggy discussion handoff.
 * Browser: attaches BiggyWorkspaceDiscussionStorage on globalThis.
 * Node tests: module.exports factory(storage).
 */
(function bootstrap(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  root.BiggyWorkspaceDiscussionStorage = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function workspaceDiscussionStorageFactory() {
  const LEGACY_PENDING = 'biggy-workspace-discussion-pending';
  const LEGACY_LAST = 'biggy-workspace-discussion-last';
  const LEGACY_REJECTED = 'biggy-workspace-discussion-rejected';
  const QUARANTINE_PREFIX = 'biggy-workspace-discussion-migration-quarantine';

  function pendingKey(sessionId) {
    return `biggy-workspace-discussion-pending:${String(sessionId || '')}`;
  }

  function moduleScope(context) {
    if (!context) return '';
    const fields = ['module', 'scope_id', 'source', 'provenance'];
    if (!context || typeof context !== 'object' || Array.isArray(context)
        || Object.keys(context).length !== fields.length
        || fields.some(key => typeof context[key] !== 'string' || !context[key] || context[key].length > 100)
        || !['library', 'argus', 'workspace', 'planner', 'project_review', 'tool_armory'].includes(context.module)) {
      throw new Error('Invalid module discussion context. Nothing was sent.');
    }
    if(context.module==='tool_armory' && (context.scope_id!=='tool_armory' || context.source!=='tool_armory' || context.provenance!=='owner_gui'))
      throw new Error('Invalid module discussion context. Nothing was sent.');
    return encodeURIComponent(JSON.stringify(Object.fromEntries(fields.map(key => [key, context[key]]))));
  }

  function sameModuleScope(record, context) {
    return moduleScope(record?.snapshot?.module_context) === moduleScope(context);
  }

  function lastKey(sessionId, context) {
    const scope = moduleScope(context);
    return `biggy-workspace-discussion-last:${String(sessionId || '')}${scope ? ':' + scope : ''}`;
  }

  function rejectedKey(sessionId, context) {
    const scope = moduleScope(context);
    return `biggy-workspace-discussion-rejected:${String(sessionId || '')}${scope ? ':' + scope : ''}`;
  }

  function migrationQuarantineKey(slot, sessionId, requestId) {
    return `${QUARANTINE_PREFIX}:${slot}:${String(sessionId || 'global')}:${String(requestId || 'unknown')}`;
  }

  function parseRecord(raw) {
    if (!raw) return null;
    try {
      const record = JSON.parse(raw);
      return record && typeof record === 'object' ? record : null;
    } catch (_) {
      return null;
    }
  }

  function recordIdentity(record) {
    if (!record || typeof record !== 'object') return '';
    return `${String(record.session_id || '')}\0${String(record.request_id || '')}`;
  }

  function safeSetItem(ls, key, value) {
    try {
      ls.setItem(key, value);
      return true;
    } catch (_) {
      return false;
    }
  }

  function quarantineLegacyRaw(ls, quarantineKey, legacyKey, raw) {
    if (!safeSetItem(ls, quarantineKey, raw)) return false;
    ls.removeItem(legacyKey);
    return true;
  }

  function migrateLegacySlot(ls, legacyKey, slotName, destKeyFn) {
    const raw = ls.getItem(legacyKey);
    if (!raw) return;
    const record = parseRecord(raw);
    if (!record) {
      quarantineLegacyRaw(ls, `${QUARANTINE_PREFIX}:${slotName}:unparsed`, legacyKey, raw);
      return;
    }
    const sid = String(record.session_id || '');
    if (!sid) {
      quarantineLegacyRaw(ls, `${QUARANTINE_PREFIX}:${slotName}:no-session`, legacyKey, raw);
      return;
    }
    const destKey = destKeyFn(sid);
    const existingRaw = ls.getItem(destKey);
    if (!existingRaw) {
      if (safeSetItem(ls, destKey, raw)) ls.removeItem(legacyKey);
      return;
    }
    const existing = parseRecord(existingRaw);
    if (existing && recordIdentity(existing) === recordIdentity(record)) {
      ls.removeItem(legacyKey);
      return;
    }
    const qKey = migrationQuarantineKey(slotName, sid, record.request_id);
    quarantineLegacyRaw(ls, qKey, legacyKey, raw);
  }

  function migrateLegacyDiscussionStorage(ls) {
    if (!ls || typeof ls.getItem !== 'function') return;
    migrateLegacySlot(ls, LEGACY_PENDING, 'pending', pendingKey);
    migrateLegacySlot(ls, LEGACY_LAST, 'last', lastKey);
    migrateLegacySlot(ls, LEGACY_REJECTED, 'rejected', rejectedKey);
  }

  function getPending(ls, sessionId) {
    migrateLegacyDiscussionStorage(ls);
    const raw = ls.getItem(pendingKey(sessionId));
    const record = parseRecord(raw);
    if (raw && (!record || record.session_id !== String(sessionId || '')
        || typeof record.request_id !== 'string' || !record.request_id.trim()
        || typeof record.question !== 'string' || !record.snapshot || typeof record.snapshot !== 'object'
        || Array.isArray(record.snapshot))) {
      throw new Error('A retained request cannot be read. Nothing was replaced or resent.');
    }
    return record;
  }

  function setPending(ls, sessionId, record) {
    migrateLegacyDiscussionStorage(ls);
    const existing = getPending(ls, sessionId);
    if (existing && (recordIdentity(existing) !== recordIdentity(record)
        || JSON.stringify(existing) !== JSON.stringify(record))) {
      throw new Error('A prior request is retained. Nothing was replaced or resent.');
    }
    const ok = safeSetItem(ls, pendingKey(sessionId), JSON.stringify(record));
    if (!ok) {
      throw new Error('Workspace discussion pending could not be saved in this browser.');
    }
  }

  function clearPending(ls, sessionId, requestId) {
    if (requestId !== undefined) {
      const current = getPending(ls, sessionId);
      if (!current || current.session_id !== sessionId || current.request_id !== requestId) return false;
    }
    ls.removeItem(pendingKey(sessionId));
    return true;
  }

  function getLast(ls, sessionId, context) {
    migrateLegacyDiscussionStorage(ls);
    const record = parseRecord(ls.getItem(lastKey(sessionId, context)));
    if (record && (record.session_id !== String(sessionId || '') || !sameModuleScope(record, context))) {
      throw new Error('Retained discussion identity does not match this module and conversation.');
    }
    return record;
  }

  function setLast(ls, sessionId, record) {
    migrateLegacyDiscussionStorage(ls);
    const ok = safeSetItem(ls, lastKey(sessionId, record?.snapshot?.module_context), JSON.stringify(record));
    if (!ok) {
      throw new Error('Workspace discussion last record could not be saved in this browser.');
    }
  }

  function getRefreshRecord(ls, sessionId, context) {
    migrateLegacyDiscussionStorage(ls);
    const sid = String(sessionId || '');
    if (!sid) return null;
    const pending = getPending(ls, sid);
    // Omitted context reconciles the exact pending request, never a guessed module.
    if (pending && (context === undefined || sameModuleScope(pending, context))) return pending;
    const last = getLast(ls, sid, context);
    if (last || context?.module !== 'tool_armory') return last;
    const rejected = parseRecord(ls.getItem(rejectedKey(sid, context)));
    if (!rejected) return null;
    if (rejected.session_id !== sid || !sameModuleScope(rejected, context)
        || typeof rejected.request_id !== 'string'
        || !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(rejected.request_id)
        || typeof rejected.question !== 'string' || !rejected.question.trim()
        || !rejected.snapshot || typeof rejected.snapshot !== 'object' || Array.isArray(rejected.snapshot))
      throw new Error('Retained Armory request identity cannot be read. Nothing was resent.');
    return rejected;
  }

  function retainRejected(ls, record) {
    migrateLegacyDiscussionStorage(ls);
    const sid = String(record?.session_id || '');
    if (!sid) return false;
    const pending = getPending(ls, sid);
    if (!pending || pending.session_id !== record.session_id || pending.request_id !== record.request_id) {
      return false;
    }
    const ok = safeSetItem(
      ls,
      rejectedKey(sid, record?.snapshot?.module_context),
      JSON.stringify({ ...record, status: 'discussion_requires_review' }),
    );
    if (!ok) return false;
    clearPending(ls, sid, record.request_id);
    return true;
  }

  function hasPendingForSession(ls, sessionId) {
    return Boolean(getPending(ls, sessionId));
  }

  return {
    LEGACY_PENDING,
    LEGACY_LAST,
    QUARANTINE_PREFIX,
    moduleScope,
    sameModuleScope,
    pendingKey,
    lastKey,
    rejectedKey,
    migrationQuarantineKey,
    migrateLegacyDiscussionStorage,
    getPending,
    setPending,
    clearPending,
    getLast,
    setLast,
    getRefreshRecord,
    retainRejected,
    hasPendingForSession,
    parseRecord,
    recordIdentity,
    safeSetItem,
  };
});
