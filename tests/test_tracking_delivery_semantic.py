"""Semantic VM tests for live NOAA nowCOAST dialog delivery (production JS paths)."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VM = REPO / "tests" / "fixtures" / "run_nowcoast_delivery_vm.mjs"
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


class NowcoastDeliverySemanticTests(unittest.TestCase):
    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_speech_refresh_preserves_map_until_route_changes(self) -> None:
        out = _run_vm("stable_map_hydration")
        self.assertEqual(out["stable"], {"invalidations": 1, "mapRenders": 1})
        self.assertTrue(out["preserved"])
        self.assertEqual(out["changed"], {"invalidations": 2, "mapRenders": 2})

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_async_failure_then_retry_success_marks_correlation_once(self) -> None:
        out = _run_vm("retry_success")
        self.assertTrue(out["ok"])
        self.assertGreaterEqual(out["openCalls"], 3)
        self.assertTrue(out["marked"])
        self.assertTrue(out["visible"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_script_load_failure_does_not_consume_correlation(self) -> None:
        out = _run_vm("script_load_failure")
        self.assertFalse(out["ok"])
        self.assertFalse(out["marked"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_provider_false_terminal_failure(self) -> None:
        out = _run_vm("provider_false_terminal")
        self.assertFalse(out["ok"])
        self.assertFalse(out["marked"])
        self.assertEqual(out["openCalls"], 3)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_provider_hidden_dialog_not_counted_as_rendered(self) -> None:
        out = _run_vm("provider_true_hidden_backdrop")
        self.assertFalse(out["ok"])
        self.assertFalse(out["ack"].get("map_rendered"))

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_duplicate_completion_does_not_reopen(self) -> None:
        out = _run_vm("duplicate_after_success")
        self.assertTrue(out["first"])
        self.assertTrue(out["second"])
        self.assertEqual(out["openCalls"], 1)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_dismissed_correlation_blocks_open(self) -> None:
        out = _run_vm("dismiss_blocks_reopen")
        self.assertTrue(out["ok"])
        self.assertEqual(out["openCalls"], 0)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_session_change_aborts_pending_open(self) -> None:
        out = _run_vm("session_change_while_pending")
        self.assertFalse(out["ok"])
        self.assertFalse(out["marked"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_epoch_change_aborts_open(self) -> None:
        out = _run_vm("epoch_change_while_open")
        self.assertFalse(out["ok"])
        self.assertFalse(out["marked"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_handoff_ack_describes_noaa_dialog_not_weather_card(self) -> None:
        out = _run_vm("handoff_radar_ack_noaa")
        self.assertTrue(out["ok"])
        ack = out["ack"]
        self.assertEqual(ack.get("delivery_surface"), "noaa_nowcoast_dialog")
        self.assertTrue(ack.get("map_rendered"))
        self.assertTrue(ack.get("nowcoast_dialog_visible"))
        self.assertTrue(ack.get("dialog_visible"))
        self.assertNotEqual(ack.get("layout_slot"), "docked_landing_panel")

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_handoff_open_failure_returns_false_and_honest_ack(self) -> None:
        out = _run_vm("handoff_open_fail_blocks_completion")
        self.assertFalse(out["ok"])
        ack = out["ack"]
        self.assertFalse(ack.get("map_rendered"))
        self.assertTrue(ack.get("nowcoast_open_failed"))

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_home_dismiss_aborts_delayed_open(self) -> None:
        out = _run_vm("delayed_open_after_home_dismiss")
        self.assertFalse(out["ok"])
        self.assertEqual(out["openCalls"], 0)


class PttHydrationHandoffFailureTests(unittest.TestCase):
    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_hydration_returns_false_when_handoff_reports_map_failure(self) -> None:
        vm = REPO / "tests" / "fixtures" / "run_ptt_hydration_vm.mjs"
        proc = subprocess.run(
            [NODE, str(vm), "handoff_map_failure"],
            text=True,
            capture_output=True,
            check=False,
        )
        lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        out = json.loads(lines[-1])
        self.assertFalse(out["hydrated"])
        self.assertFalse(out["refresh_ok"])


if __name__ == "__main__":
    unittest.main()
