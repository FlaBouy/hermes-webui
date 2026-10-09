"""Regression: messages.js callsite must pass home epoch/peek before session merge."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HELPER_JS = REPO / "static" / "biggy_fast_voice_completion.js"
MESSAGES_JS = REPO / "static" / "messages.js"
NODE = shutil.which("node")


def _run_node(script: str) -> dict:
    assert NODE, "node is required"
    result = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout)


class FastVoiceCallsiteRegressionTests(unittest.TestCase):
    def test_messages_js_passes_home_fields_to_should_apply(self) -> None:
        text = MESSAGES_JS.read_text(encoding="utf-8")
        self.assertIn("_bvGuardCtx", text)
        self.assertIn("homeDismissBaselineAt:_bvHomeBaselineAtSend", text)
        self.assertIn("homeDismissPeek:_bvHomePeek", text)
        self.assertIn("runFastVoicePostStartBranch", text)
        self.assertIn("_bvBranch.presented", text)
        self.assertIn("skipTravelHandoff", text)
        self.assertNotIn("S.activeStreamId=null;\n    delete INFLIGHT", text)
        self.assertIn("_bvGuardCtx", text)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_callsite_without_home_fields_reopens_merge_after_home(self) -> None:
        """Documents the bug: incomplete ctx matches old messages.js callsite."""
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const api = sandbox.BiggyFastVoiceCompletion;
const sid = 'sess-live';
const startData = {{ session_id: sid, session: {{ session_id: sid, messages: [{{role:'assistant', content:'late'}}] }} }};
let homeDismissedSession = sid;
let homeDismissedAt = 0;
const baselineAtSend = 0;
homeDismissedAt = 250;
const peek = {{ session: homeDismissedSession, at: homeDismissedAt }};
const incomplete = {{ activeSid: sid, currentSessionId: sid, startData }};
const complete = {{ activeSid: sid, currentSessionId: sid, startData, homeDismissBaselineAt: baselineAtSend, homeDismissPeek: peek }};
const legacyApply = api.shouldApplyReturnedSession(incomplete);
const fixed = api.resolveReturnedSessionApply(complete);
console.log(JSON.stringify({{ legacyApply, fixed }}));
"""
        out = _run_node(script)
        self.assertTrue(out["legacyApply"], "legacy incomplete ctx ignores home epoch")
        self.assertFalse(out["fixed"]["applySession"])
        self.assertTrue(out["fixed"]["homeBlocked"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_home_handler_epoch_blocks_late_payload(self) -> None:
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const api = sandbox.BiggyFastVoiceCompletion;
const sid = 'sess-live';
let homeDismissedSession = '';
let homeDismissedAt = 0;
function homeBaseline(s) {{
  if (!homeDismissedAt || String(s) !== homeDismissedSession) return {{ session: '', at: 0 }};
  return {{ session: homeDismissedSession, at: homeDismissedAt }};
}}
const baselineAtSend = homeBaseline(sid).at;
homeDismissedSession = sid;
homeDismissedAt = 300;
const ctx = {{
  activeSid: sid,
  currentSessionId: sid,
  startData: {{ session_id: sid }},
  homeDismissBaselineAt: baselineAtSend,
  homeDismissPeek: homeBaseline(sid),
}};
console.log(JSON.stringify(api.resolveReturnedSessionApply(ctx)));
"""
        out = _run_node(script)
        self.assertTrue(out["homeBlocked"])
        self.assertFalse(out["applySession"])


if __name__ == "__main__":
    unittest.main()
