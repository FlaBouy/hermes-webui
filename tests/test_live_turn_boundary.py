"""Live conversation lane must not replay a loaded session as a new voice turn."""

import subprocess
from pathlib import Path

BRAND = Path("/Users/rick/hermes-webui/static/biggy-brand.js").read_text(encoding="utf-8")
NODE = r"""
const fs = require('fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('function createLiveTurnBoundary()');
const end = source.indexOf('const liveTurn = createLiveTurnBoundary();');
if (start < 0 || end < start) throw new Error('boundary function not found');
const factory = new Function(`${source.slice(start, end)}; return createLiveTurnBoundary;`)();
const old = [
  { role: 'user', content: 'Tell me a Marine story', timestamp: 1725000000 },
  { role: 'assistant', content: 'The Marine story response', timestamp: 1725000001 },
];
const boundary = factory();
const epoch = boundary.begin(old);
const stalePoll = boundary.accept(old, epoch);
if (stalePoll.stale || stalePoll.messages.length) {
  throw new Error('stale session poll was painted');
}
const late = factory();
const first = late.begin(old);
late.begin([{ role: 'user', content: 'map Auburn versus Vandy', timestamp: 1758500000, _current_turn: true }]);
const delayed = late.accept(old, first);
if (!delayed.stale || delayed.messages.length) {
  throw new Error('delayed old poll replaced the new turn');
}
const failed = factory();
failed.begin(old);
failed.fail('Have Argus route a map to Auburn versus Vandy', 'Authentication required');
const shown = failed.visible(old);
const text = shown.map((row) => row.content).join('\n');
if (text.includes('Marine') || !text.includes('Auburn') || !text.includes('Authentication required')) {
  throw new Error('failed turn did not keep its own transcript');
}
const accepted = factory();
const current = accepted.begin(old);
const fresh = accepted.accept(old.concat([
  { role: 'user', content: 'Have Argus route a map', timestamp: 1758500002 },
]), current);
if (fresh.stale || fresh.messages.length !== 1 || fresh.messages[0].content.includes('Marine')) {
  throw new Error('new request still included old bubbles');
}
console.log('ok');
"""


def test_brand_binds_live_lane_to_the_new_turn():
    assert "function createLiveTurnBoundary()" in BRAND
    assert "function bindLiveTurnFromStatus" in BRAND
    assert "liveTurn.visible(stored)" in BRAND
    assert "CONVERSATION // HISTORY" in BRAND
    assert "accepted.stale || !accepted.messages.length" in BRAND
    subprocess.run(
        ["node", "-e", NODE, "/Users/rick/hermes-webui/static/biggy-brand.js"],
        check=True,
        capture_output=True,
        text=True,
    )
