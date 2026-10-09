"""remaining-general-routing.md items 1-3 (source-backed, no live mutation)."""

from __future__ import annotations

import json
from pathlib import Path
import unittest
from unittest.mock import patch

from api.biggy_voice_route import _finalize_local_fast_voice_reply, request_fast_voice_reply
from api.native_gpt_entry import (
    composer_requires_biggy_gpt_gate,
    execute_sync_composer_gpt_primary_turn,
    should_defer_argus_hard_bind,
    should_set_keyword_argus_escalation,
)
from api.pa_core_weather_location import resolve_n8n_weather_location

STORM_ASK = "show me the hurricane tracking map in the Gulf with forecast cone"


class _BiggySession:
    session_id = "sess-routing-1"
    profile = "biggy"
    messages: list = []


class GeneralRoutingRepairTests(unittest.TestCase):
    def test_biggy_storm_ask_requires_gpt_gate_when_gpt_primary_off(self) -> None:
        with patch.dict("os.environ", {"BIGGY_GPT_PRIMARY": "0"}, clear=False):
            self.assertTrue(composer_requires_biggy_gpt_gate(_BiggySession(), STORM_ASK))

    def test_biggy_natural_ask_defers_argus_hard_bind(self) -> None:
        self.assertTrue(should_defer_argus_hard_bind(_BiggySession(), STORM_ASK))

    def test_biggy_natural_ask_skips_keyword_argus_escalation(self) -> None:
        self.assertFalse(should_set_keyword_argus_escalation(_BiggySession(), STORM_ASK))

    def test_explicit_ui_weather_action_still_escalates(self) -> None:
        body = {"deterministic_weather_ui_action": "radar://open"}
        self.assertTrue(should_set_keyword_argus_escalation(_BiggySession(), "", body=body))
        self.assertFalse(should_defer_argus_hard_bind(_BiggySession(), "", body=body))

    def test_resolve_n8n_label_only_forecast_requires_zip(self) -> None:
        zip_code, err = resolve_n8n_weather_location(
            "regional_forecast",
            {"location_label": "Gulf Coast near Panama City"},
        )
        self.assertEqual(zip_code, "")
        self.assertEqual(err, "weather_location_required")

    def test_resolve_n8n_gulf_tracking_allows_blank_zip(self) -> None:
        zip_code, err = resolve_n8n_weather_location("gulf_storm_tracking", {})
        self.assertEqual(zip_code, "")
        self.assertIsNone(err)

    def test_sync_composer_provider_unavailable_not_fake_local_completed(self) -> None:
        def _fake_voice(*_a, **_k):
            return {
                "delivery_state": "provider_unavailable",
                "agent_handoff": True,
                "timing": {"request_id": "rid-1"},
            }

        def _complete(_session, _msg, *, request_id=None):
            return {"delivery_state": "provider_unavailable", "ok": False}

        out = execute_sync_composer_gpt_primary_turn(
            _BiggySession(),
            STORM_ASK,
            body={},
            request_id="rid-1",
            system_context="",
            voice_personality="biggy",
            request_fast_voice_reply=_fake_voice,
            record_pending_gpt_handoff=lambda *a, **k: None,
            complete_sync_governed_handoff_fn=_complete,
        )
        self.assertEqual(out.get("status"), "routing_error")
        self.assertEqual(out["routed"].get("delivery_state"), "gpt_governed_handoff_unavailable")

    def test_finalize_local_blocks_agent_turn_protocol(self) -> None:
        out = _finalize_local_fast_voice_reply(
            "AGENT_TURN",
            rid="req-local-1",
            model="local-qwen",
            story=False,
            timing={"request_id": "req-local-1"},
            force_local_ordinary_fallback=True,
        )
        self.assertEqual(out.get("delivery_state"), "gpt_governed_handoff_unavailable")

    def test_finalize_local_allows_ordinary_answer(self) -> None:
        out = _finalize_local_fast_voice_reply(
            "It is 72 degrees and clear.",
            rid="req-local-2",
            model="local-qwen",
            story=False,
            timing={"request_id": "req-local-2"},
            force_local_ordinary_fallback=True,
        )
        self.assertEqual(out.get("delivery_state"), "completed")
        self.assertEqual(out.get("backend"), "local")

    def test_finalize_local_blocks_json_plan_protocol(self) -> None:
        plan = (
            '{"read_objective":"x","structured_intent":{"kind":"owner_read","needs_evidence":true,'
            '"write_requested":false},"allowed_read_tools":["weather_read"],'
            '"weather_operation":"gulf_storm_tracking"}\nAGENT_TURN'
        )
        out = _finalize_local_fast_voice_reply(
            plan,
            rid="req-local-3",
            model="local-qwen",
            story=False,
            timing={"request_id": "req-local-3"},
            force_local_ordinary_fallback=True,
        )
        self.assertEqual(out.get("delivery_state"), "gpt_governed_handoff_unavailable")


    def test_finalize_local_blocks_json_plan_without_agent_tail(self) -> None:
        plan = (
            '{"read_objective":"Gulf storm map","structured_intent":{"kind":"owner_read",'
            '"needs_evidence":true,"write_requested":false},"allowed_read_tools":["weather_read"],'
            '"weather_operation":"gulf_storm_tracking"}'
        )
        out = _finalize_local_fast_voice_reply(
            plan,
            rid="req-local-4",
            model="local-qwen",
            story=False,
            timing={"request_id": "req-local-4"},
            force_local_ordinary_fallback=True,
        )
        self.assertEqual(out.get("delivery_state"), "gpt_governed_handoff_unavailable")

    def test_finalize_local_blocks_truncated_json_plan(self) -> None:
        truncated = (
            '{"read_objective":"x","structured_intent":{"kind":"owner_read","needs_evidence":true,'
            '"write_requested":false},"allowed_read_tools":["weather_read"],"weather_operation":"gulf_storm_tr'
        )
        out = _finalize_local_fast_voice_reply(
            truncated,
            rid="req-local-5",
            model="local-qwen",
            story=False,
            timing={"request_id": "req-local-5"},
            force_local_ordinary_fallback=True,
        )
        self.assertEqual(out.get("delivery_state"), "gpt_governed_handoff_unavailable")

    def test_finalize_local_allows_ordinary_non_plan_json(self) -> None:
        out = _finalize_local_fast_voice_reply(
            '{"status":"ok","detail":"saved"}',
            rid="req-local-6",
            model="local-qwen",
            story=False,
            timing={"request_id": "req-local-6"},
            force_local_ordinary_fallback=True,
        )
        self.assertEqual(out.get("delivery_state"), "completed")

    def test_force_local_mocked_json_plan_without_marker_not_completed(self) -> None:
        plan = (
            '{"read_objective":"Gulf storm map","structured_intent":{"kind":"owner_read",'
            '"needs_evidence":true,"write_requested":false},"allowed_read_tools":["weather_read"],'
            '"weather_operation":"gulf_storm_tracking"}'
        )
        chunk = json.dumps({"choices": [{"delta": {"content": plan}}]})
        payload = f"data: {chunk}\n\ndata: [DONE]\n\n".encode()

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                for line in payload.split(b"\n"):
                    if line:
                        yield line + b"\n"

        out = request_fast_voice_reply(
            "how is the weather",
            personality="biggy",
            conversation_scope="biggy:sess-1",
            force_local_ordinary_fallback=True,
            verified_provider_unavailable=True,
            opener=lambda *a, **k: _Resp(),
        )
        self.assertEqual(out.get("delivery_state"), "gpt_governed_handoff_unavailable")

    def test_force_local_requires_verified_provider_unavailable(self) -> None:
        out = request_fast_voice_reply(
            "how is the weather",
            personality="biggy",
            conversation_scope="biggy:sess-1",
            force_local_ordinary_fallback=True,
            verified_provider_unavailable=False,
        )
        self.assertEqual(out.get("delivery_state"), "fallback_not_verified")

    def test_index_keeps_messages_v9_without_manual_brand_storm_glass_tags(self) -> None:
        root = Path(__file__).resolve().parents[1]
        index = (root / "static" / "index.html").read_text(encoding="utf-8")
        brand = (root / "static" / "biggy-brand.js").read_text(encoding="utf-8")
        self.assertIn("messages.js?v=dialog-schedule-ack-sync-20261009-v13", index)
        self.assertIn("biggy_fast_voice_completion.js?v=dialog-schedule-recovery-20261009-v11", index)
        self.assertIn("dialog-schedule-argus-tts-20261009-v1", index)
        for line in index.splitlines():
            if "biggy-brand" in line:
                self.fail(f"manual biggy-brand tag must not be in index: {line}")
        self.assertNotIn("__BIGGY_BRAND_ASSET_TAG__", brand)
        self.assertIn("BRAND_ASSET_VERSION", brand)
        self.assertIn("document.currentScript", brand)

if __name__ == "__main__":
    unittest.main()
