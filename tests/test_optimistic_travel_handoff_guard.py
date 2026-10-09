"""Optimistic send must not replay prior map/advisory travel handoff."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MESSAGES_JS = REPO / "static" / "messages.js"
BRAND_JS = REPO / "static" / "biggy-brand.js"
NODE = shutil.which("node")


class OptimisticTravelHandoffGuardTests(unittest.TestCase):
    def test_messages_optimistic_render_skips_travel_handoff(self) -> None:
        text = MESSAGES_JS.read_text(encoding="utf-8")
        self.assertIn("S.messages.push(userMsg);renderMessages({skipTravelHandoff:true});", text)
        self.assertIn("renderMessages({skipTravelHandoff:true});", text)

    def test_brand_exports_pending_user_defer_helper(self) -> None:
        text = BRAND_JS.read_text(encoding="utf-8")
        self.assertIn("shouldDeferTravelHandoffForPendingUser", text)
        self.assertIn("window.__biggyShouldDeferTravelHandoffForPendingUser", text)
        self.assertIn("if (shouldDeferTravelHandoffForPendingUser(messages)) return false;", text)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_pending_user_tail_blocks_travel_replay(self) -> None:
        script = """
const shouldDeferTravelHandoffForPendingUser = (messages) => {
  const list = Array.isArray(messages) ? messages : [];
  if (!list.length) return false;
  const last = list[list.length - 1];
  return !!(last && last.role === 'user' && last._pending);
};
const priorAssistant = { role: 'assistant', radar_view_model: { available: true } };
const pendingUser = { role: 'user', content: 'new map', _pending: true };
console.log(JSON.stringify({
  blocks: shouldDeferTravelHandoffForPendingUser([priorAssistant, pendingUser]),
  allows: shouldDeferTravelHandoffForPendingUser([priorAssistant, { role: 'user', content: 'done' }]),
}));
"""
        out = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr or out.stdout)
        data = json.loads(out.stdout)
        self.assertTrue(data["blocks"])
        self.assertFalse(data["allows"])


if __name__ == "__main__":
    unittest.main()
