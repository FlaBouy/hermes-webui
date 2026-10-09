"""Production pedal processing quick-ack bind guards (Node VM)."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VM = REPO / "tests" / "fixtures" / "run_ptt_pedal_quick_ack_bind_vm.mjs"
NODE = shutil.which("node")


def _run_vm(case: str) -> dict:
    assert NODE, "node required"
    proc = subprocess.run(
        [NODE, str(VM), case],
        text=True,
        capture_output=True,
        check=False,
    )
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
    assert proc.returncode == 0, proc.stderr or proc.stdout
    return json.loads(lines[-1])


@unittest.skipIf(NODE is None, "node not on PATH")
class PttPedalQuickAckBindVmTests(unittest.TestCase):
    def test_current_biggy_processing_ack_accepted_once(self) -> None:
        out = _run_vm("current_processing_accept")
        self.assertEqual(out["boundSid"], "1413dff0aabc")
        self.assertEqual(out["boundRid"], "req-current")
        self.assertEqual(out["spoke"], 0)
        self.assertGreaterEqual(out["revealCalls"], 1)

    def test_stale_started_rejected(self) -> None:
        out = _run_vm("stale_started_rejected")
        self.assertEqual(out["bound"], "")

    def test_ended_inactive_rejected(self) -> None:
        out = _run_vm("ended_inactive_rejected")
        self.assertEqual(out["bound"], "")

    def test_foreign_smedley_rejected(self) -> None:
        out = _run_vm("foreign_smedley_rejected")
        self.assertEqual(out["bound"], "")

    def test_wrong_session_rejected(self) -> None:
        out = _run_vm("wrong_session_rejected")
        self.assertEqual(out["bound"], "")

    def test_old_request_disposition_blocks_rebind(self) -> None:
        out = _run_vm("old_request_rejected")
        self.assertEqual(out["bound"], "req-other")

    def test_server_receipt_does_not_call_browser_speak(self) -> None:
        out = _run_vm("server_receipt_no_speak")
        self.assertEqual(out["spoke"], 0)
        self.assertEqual(out["bound"], "req-current")
        self.assertGreaterEqual(out["revealCalls"], 1)


if __name__ == "__main__":
    unittest.main()
