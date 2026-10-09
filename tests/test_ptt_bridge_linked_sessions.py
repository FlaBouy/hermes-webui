"""PTT bridge per-instance linked_sessions contract (read-only from ptt_bridge.py)."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

BRIDGE = Path("/Users/rick/bin/ptt_bridge.py")


def _load_bridge():
    if not BRIDGE.is_file():
        return None
    import sys

    bin_dir = str(BRIDGE.parent)
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    spec = importlib.util.spec_from_file_location("ptt_bridge", BRIDGE)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    try:
        spec.loader.exec_module(mod)
    except ModuleNotFoundError:
        return None
    return mod


class PttBridgeLinkedSessionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bridge = _load_bridge()
        if cls.bridge is None:
            raise unittest.SkipTest("ptt_bridge.py not on host")

    def setUp(self) -> None:
        self.bridge.reset_state()

    def test_status_exposes_linked_sessions_map_and_legacy_field(self) -> None:
        b = self.bridge
        b.post_browser_session("sess-biggy", instance="biggy")
        b.post_browser_session("sess-smedley", instance="smedley")
        b.post_pedal_heartbeat({"phase": "idle", "instance": "biggy"})
        status = b.get_status()
        self.assertIsInstance(status.get("linked_sessions"), dict)
        self.assertEqual(status["linked_sessions"].get("biggy"), "sess-biggy")
        self.assertEqual(status["linked_sessions"].get("smedley"), "sess-smedley")
        self.assertIn(status.get("linked_session_id"), {"sess-biggy", "sess-smedley"})

    def test_gui_linked_session_helper_prefers_per_instance_slot(self) -> None:
        brand = (Path(__file__).resolve().parents[1] / "static" / "biggy-brand.js").read_text(
            encoding="utf-8",
        )
        self.assertIn("function pttLinkedSessionIdFromStatus", brand)
        self.assertIn("linked_sessions", brand.split("function pttLinkedSessionIdFromStatus", 1)[1][:400])
