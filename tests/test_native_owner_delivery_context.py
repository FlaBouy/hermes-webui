"""Native GPT context must surface genuine owner-visible delivery receipts only."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from api.native_owner_delivery_context import owner_visible_delivery_context_block


class _Session:
    def __init__(self, messages):
        self.messages = messages
        self.session_id = "sess-1"


class NativeOwnerDeliveryContextTests(unittest.TestCase):
    def test_empty_session_emits_no_block(self) -> None:
        self.assertEqual(owner_visible_delivery_context_block(_Session([])), "")

    def test_includes_render_ack_when_timing_file_exists(self) -> None:
        corr = "biggy-ask-jarvis-20261009T050959Z-e5db11aa"
        messages = [
            {
                "role": "assistant",
                "content": "briefing",
                "_correlation_id": corr,
                "delivery_presentation": "gulf_storm_tracking_map",
                "radar_view_model": {"auto_open_in_gui_dialog": True},
            },
        ]
        timing = {
            "render_ack": {
                "map_rendered": False,
                "raw": {
                    "map_rendered": False,
                    "dialog_visible": False,
                    "panel_visible": True,
                    "nowcoast_open_failed": True,
                },
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp) / f"{corr}.json"
            tpath.write_text(json.dumps(timing), encoding="utf-8")
            with patch("api.argus_route.timing_path_for", return_value=tpath):
                block = owner_visible_delivery_context_block(_Session(messages))
        self.assertIn("OWNER-VISIBLE DELIVERY EVIDENCE", block)
        payload = json.loads(block.split(":\n", 1)[1])
        row = payload["owner_visible_delivery_evidence"][0]
        self.assertEqual(row["correlation_id"], corr)
        self.assertFalse(row["client_render_ack"]["map_rendered"])
        self.assertFalse(row["client_render_ack"]["dialog_visible"])
        self.assertIn("unverified", payload["interpretation"].lower())
        self.assertIn("delegation-only", payload["interpretation"].lower())

    def test_no_fabricated_ack_without_timing_file(self) -> None:
        messages = [
            {
                "role": "assistant",
                "content": "ok",
                "_correlation_id": "corr-no-file",
                "delivery_presentation": "text_only",
            },
        ]
        with patch("api.argus_route.timing_path_for", return_value=Path("/nonexistent/corr.json")):
            block = owner_visible_delivery_context_block(_Session(messages))
        self.assertIn("corr-no-file", block)
        self.assertNotIn('"client_render_ack":', block)
