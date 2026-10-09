"""Production nowCOAST open shouldOpen guard (no stale close of unrelated dialogs)."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VM = REPO / "tests" / "fixtures" / "run_nowcoast_should_open_vm.mjs"
NODE = shutil.which("node")


class NowcoastShouldOpenGuardTests(unittest.TestCase):
    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_stale_should_open_returns_false_without_close_or_init(self) -> None:
        proc = subprocess.run([NODE, str(VM)], text=True, capture_output=True, check=False)
        lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        out = json.loads(lines[-1])
        self.assertFalse(out["afterBlock"]["blockedBeforeShow"])
        self.assertEqual(out["afterBlock"]["closeCalls"], 0)
        self.assertEqual(out["afterBlock"]["initMapCalls"], 0)
        self.assertFalse(out["blockedAfterCatalog"])
        self.assertEqual(out["closeCallsFinal"], 0)
        self.assertEqual(out["initMapCallsFinal"], 0)


if __name__ == "__main__":
    unittest.main()
