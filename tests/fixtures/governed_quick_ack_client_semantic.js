const GOVERNED_QUICK_ACK_STORE_KEY = 'hermes-governed-quick-ack-v1';
let biggySyncProgressBound = { sid: '', requestId: '' };

function governedQuickAckDispositionStore() {
  return JSON.parse('{"s1":{"req-a":{"dispatched":true,"at":1}}}');
}

function governedQuickAckDisposition(sid, requestId) {
  const bucket = governedQuickAckDispositionStore()[String(sid || '')];
  if (!bucket) return null;
  return bucket[String(requestId || '')] || null;
}

function governedQuickAckMatchesBoundTurn(sid, requestId) {
  const bound = biggySyncProgressBound;
  if (bound.sid && String(sid || '') !== bound.sid) return false;
  if (bound.requestId && String(requestId || '') !== bound.requestId) return false;
  return true;
}

biggySyncProgressBound = { sid: 's1', requestId: 'req-b' };
const blocksReplay = governedQuickAckDisposition('s1', 'req-a') !== null;
const rejectsStaleRid = !governedQuickAckMatchesBoundTurn('s1', 'req-a');
console.log(JSON.stringify({ blocks_replay: blocksReplay, rejects_stale_rid: rejectsStaleRid }));
