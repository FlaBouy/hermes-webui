"""Top-level composer entry must reach native GPT before Argus/storm hard-bind."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from api.biggy_gpt_governed_bridge import ENVELOPE_ATTR
from api.governed_presentation import native_governed_storm_pa_response
from api.native_gpt_entry import (
    composer_needs_gpt_before_hard_bind,
    jarvis_hard_bind_blocked,
    run_composer_gpt_primary_gate,
    should_defer_argus_hard_bind,
    should_set_keyword_argus_escalation,
)

OWNER_MAP_ASK = (
    "Argus, I asked for a trackin map for the hurricane, not a damn advisory"
)


class _Session:
    session_id = "13bebbcf7cfe"
    profile = "biggy"
    messages: list = []


class NativeGptChatEntryTests(unittest.TestCase):
    def test_workspace_handoff_rule_requires_plan_for_gui_artifacts(self) -> None:
        from api.biggy_voice_route import WORKSPACE_AGENT_HANDOFF_RULE

        self.assertIn("prose alone does not deliver artifacts", WORKSPACE_AGENT_HANDOFF_RULE)
        self.assertIn("delivery_presentation other than text_only", WORKSPACE_AGENT_HANDOFF_RULE)
        self.assertIn("owner-visible delivery", WORKSPACE_AGENT_HANDOFF_RULE.lower())
        self.assertIn("unverified", WORKSPACE_AGENT_HANDOFF_RULE.lower())
        self.assertIn("delegation-only", WORKSPACE_AGENT_HANDOFF_RULE.lower())

    def test_storm_map_ask_needs_gpt_before_hard_bind(self) -> None:
        with patch("api.native_gpt_entry.composer_gpt_primary_active", return_value=True):
            self.assertTrue(composer_needs_gpt_before_hard_bind(_Session(), OWNER_MAP_ASK, has_attachments=False))

    def test_escalation_disabled_when_gpt_primary(self) -> None:
        with patch("api.native_gpt_entry.composer_gpt_primary_active", return_value=True):
            self.assertFalse(should_set_keyword_argus_escalation(_Session(), OWNER_MAP_ASK))

    def test_natural_show_radar_still_defers_hard_bind_without_ui_body(self) -> None:
        from api.native_gpt_entry import is_explicit_deterministic_weather_ui_from_body

        with patch("api.native_gpt_entry.composer_gpt_primary_active", return_value=True):
            self.assertTrue(should_defer_argus_hard_bind(_Session(), "show me the radar for the hurricane", body={}))
            self.assertFalse(is_explicit_deterministic_weather_ui_from_body({"message": "show me the radar"}))

    def test_ui_body_action_allows_legacy_escalation(self) -> None:
        body = {"deterministic_weather_ui_action": "nowcoast://primary"}
        with patch("api.native_gpt_entry.composer_gpt_primary_active", return_value=True):
            self.assertTrue(should_set_keyword_argus_escalation(_Session(), "", body=body))
            self.assertFalse(should_defer_argus_hard_bind(_Session(), "", body=body))

    def test_defer_argus_hard_bind_for_natural_storm_ask(self) -> None:
        with patch("api.native_gpt_entry.composer_gpt_primary_active", return_value=True):
            self.assertTrue(should_defer_argus_hard_bind(_Session(), OWNER_MAP_ASK))

    def test_gate_invokes_native_provider_before_tools(self) -> None:
        plan = {
            "read_objective": "Gulf tropical cyclone tracking for owner",
            "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
            "allowed_read_tools": ["weather_read"],
            "weather_operation": "gulf_storm_tracking",
            "delivery_presentation": "gulf_storm_tracking_map",
            "owner_request_verbatim": OWNER_MAP_ASK,
        }
        gpt_reply = json.dumps(plan) + "\nAGENT_TURN"
        mock_voice = MagicMock(
            return_value={
                "agent_handoff": True,
                "delivery_state": "completed",
                "backend": "gpt",
                "timing": {"request_id": "req-entry-1"},
                "reply": gpt_reply,
            }
        )
        record = MagicMock()
        with patch("api.native_gpt_entry.composer_gpt_primary_active", return_value=True):
            out = run_composer_gpt_primary_gate(
                _Session(),
                OWNER_MAP_ASK,
                request_id="req-entry-1",
                system_context="",
                voice_personality="argus",
                request_fast_voice_reply=mock_voice,
                record_pending_gpt_handoff=record,
            )
        self.assertEqual(out.get("status"), "governed_continue")
        mock_voice.assert_called_once()
        self.assertTrue(mock_voice.call_args.kwargs.get("structured_native_governed_plan"))
        record.assert_called_once()

    def test_jarvis_hard_bind_blocked_after_governed_continue(self) -> None:
        self.assertTrue(jarvis_hard_bind_blocked(False, True))

    def test_seattle_forecast_plan_not_gulf_storm_shortcut(self) -> None:
        class S:
            session_id = "sess-sea"

        sess = S()
        setattr(
            sess,
            ENVELOPE_ATTR,
            {
                "inference_tier": "ordinary",
                "gpt_planning": {
                    "provenance": "native_gpt_json_final",
                    "read_objective": "Five-day forecast for Seattle, WA",
                    "weather_operation": "regional_forecast",
                    "delivery_presentation": "text_only",
                    "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                    "allowed_read_tools": ["weather_read"],
                },
            },
        )
        with patch("api.models.get_session", return_value=sess):
            self.assertIsNone(
                native_governed_storm_pa_response(
                    "sess-sea",
                    "Seattle forecast",
                    correlation_id="c1",
                    request_started=0.0,
                )
            )

    def test_routes_entry_wiring_present(self) -> None:
        routes = Path(__file__).resolve().parents[1] / "api" / "routes.py"
        text = routes.read_text(encoding="utf-8")
        self.assertIn("run_composer_gpt_primary_gate", text)
        self.assertIn("should_defer_argus_hard_bind", text)
        self.assertIn("composer_governed_continue", text)
        self.assertIn("jarvis_hard_bind_blocked", text)


if __name__ == "__main__":
    unittest.main()
