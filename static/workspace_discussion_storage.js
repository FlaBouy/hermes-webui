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

  function lastKey(sessionId) {
    return `biggy-workspace-discussion-last:${String(sessionId || '')}`;
  }

  function rejectedKey(sessionId) {
    return `biggy-workspace-discussion-rejected:${String(sessionId || '')}`;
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
    return parseRecord(ls.getItem(pendingKey(sessionId)));
  }

  function setPending(ls, sessionId, record) {
    migrateLegacyDiscussionStorage(ls);
    const ok = safeSetItem(ls, pendingKey(sessionId), JSON.stringify(record));
    if (!ok) {
      throw new Error('Workspace discussion pending could not be saved in this browser.');
    }
  }

  function clearPending(ls, sessionId) {
    ls.removeItem(pendingKey(sessionId));
  }

  function getLast(ls, sessionId) {
    migrateLegacyDiscussionStorage(ls);
    return parseRecord(ls.getItem(lastKey(sessionId)));
  }

  function setLast(ls, sessionId, record) {
    migrateLegacyDiscussionStorage(ls);
    const ok = safeSetItem(ls, lastKey(sessionId), JSON.stringify(record));
    if (!ok) {
      throw new Error('Workspace discussion last record could not be saved in this browser.');
    }
  }

  function getRefreshRecord(ls, sessionId) {
    migrateLegacyDiscussionStorage(ls);
    const sid = String(sessionId || '');
    if (!sid) return null;
    return getPending(ls, sid) || getLast(ls, sid);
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
      rejectedKey(sid),
      JSON.stringify({ ...record, status: 'discussion_requires_review' }),
    );
    if (!ok) return false;
    clearPending(ls, sid);
    return true;
  }

  function hasPendingForSession(ls, sessionId) {
    return Boolean(getPending(ls, sessionId));
  }

  return {
    LEGACY_PENDING,
    LEGACY_LAST,
    QUARANTINE_PREFIX,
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
