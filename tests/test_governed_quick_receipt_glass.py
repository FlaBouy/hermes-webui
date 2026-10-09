"""Glass: Biggy quick receipt visible from clean HOME during long chat/start."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tests.js_source_extract import extract_function

REPO = Path(__file__).resolve().parents[1]
BRAND_JS = REPO / "static" / "biggy-brand.js"
NODE = shutil.which("node")


def _home_dismiss_helpers_src() -> str:
    src = BRAND_JS.read_text(encoding="utf-8")
    names = [
        "ownerTurnStamp",
        "governedOutgoingQuickReceiptActive",
        "clearHomeDismissForOutgoingTurn",
        "isHomeDismissedTurn",
        "governedQuickAckMatchesBoundTurn",
        "bindGovernedQuickAckPoll",
    ]
    prelude = """
let homeDismissedSession = '';
let homeDismissedAt = 0;
let biggySyncProgressBound = { sid: '', requestId: '' };
let biggySyncProgress = { sid: '', data: null, at: 0 };
const S = { busy: true, session: { session_id: 's-home' } };
"""
    return prelude + "\n".join(extract_function(src, name) for name in names)


@unittest.skipIf(NODE is None, "node not on PATH")
class GovernedQuickReceiptGlassTests(unittest.TestCase):
    def test_pending_owner_ts_not_home_dismissed(self) -> None:
        script = f"""
{_home_dismiss_helpers_src()}
homeDismissedSession = 's-home';
homeDismissedAt = 100;
const messages = [{{ role: 'user', content: 'track gulf', _ts: 200, _pending: true }}];
console.log(JSON.stringify({{
  dismissed: isHomeDismissedTurn(messages, 's-home'),
  stamp: ownerTurnStamp(messages[0]),
}}));
"""
        out = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr or out.stdout)
        data = json.loads(out.stdout)
        self.assertFalse(data["dismissed"])
        self.assertEqual(data["stamp"], 200)

    def test_outgoing_quick_receipt_bypasses_home_dismiss(self) -> None:
        script = f"""
{_home_dismiss_helpers_src()}
homeDismissedSession = 's-home';
homeDismissedAt = 500;
biggySyncProgressBound = {{ sid: 's-home', requestId: 'req-glass' }};
biggySyncProgress = {{
  sid: 's-home',
  data: {{
    active: true,
    governed_quick_ack: {{ request_id: 'req-glass', spoken_text: 'On it.', queued: true }},
  }},
  at: Date.now(),
}};
const messages = [{{ role: 'user', content: 'old', timestamp: 10 }}];
console.log(JSON.stringify({{
  active: governedOutgoingQuickReceiptActive('s-home'),
  dismissed: isHomeDismissedTurn(messages, 's-home'),
}}));
"""
        out = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr or out.stdout)
        data = json.loads(out.stdout)
        self.assertTrue(data["active"])
        self.assertFalse(data["dismissed"])

    def test_clear_home_dismiss_for_new_send(self) -> None:
        script = f"""
{_home_dismiss_helpers_src()}
homeDismissedSession = 's-home';
homeDismissedAt = 999;
clearHomeDismissForOutgoingTurn('s-home');
console.log(JSON.stringify({{ at: homeDismissedAt, session: homeDismissedSession }}));
"""
        out = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr or out.stdout)
        data = json.loads(out.stdout)
        self.assertEqual(data["at"], 0)
        self.assertEqual(data["session"], "s-home")


if __name__ == "__main__":
    unittest.main()
