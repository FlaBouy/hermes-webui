"""Model-selected delivery_presentation for Gulf storm map (not objective regex)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from api.argus_storm_report import build_gulf_storm_delivery, build_gulf_storm_pa_response
from api.governed_presentation import (
    governed_delivery_personality_from_planning,
    governed_delivery_personality_from_routed,
)
from api.biggy_gpt_governed_bridge import ENVELOPE_ATTR
from api.governed_direct_read import try_direct_governed_read
from api.governed_presentation import (
    native_governed_storm_pa_response,
    storm_map_auto_open,
    validate_delivery_presentation,
)
from api.pa_core_gpt_plan_adapter import native_plan_to_agent_plan


class GovernedPresentationStormTests(unittest.TestCase):
    def test_validate_presentation_allowlist(self) -> None:
        self.assertEqual(validate_delivery_presentation("gulf_storm_tracking_map"), "gulf_storm_tracking_map")
        with self.assertRaises(ValueError):
            validate_delivery_presentation("open_arbitrary_url")

    def test_map_auto_open_from_plan_not_typo_paraphrase(self) -> None:
        objective = "Neutral Gulf tropical cyclone read for owner session"
        self.assertFalse(storm_map_auto_open("text_only", objective))
        self.assertTrue(storm_map_auto_open("gulf_storm_tracking_map", objective))

    def test_paraphrase_tracking_map_without_keywords_uses_plan(self) -> None:
        objective = "Owner hurricane status for Gulf (no map keywords in objective)"
        with patch("api.argus_storm_report.fetch_nhc_current_storms", return_value=([], True)):
            delivery = build_gulf_storm_delivery(
                objective,
                delivery_presentation="gulf_storm_tracking_map",
            )
        self.assertTrue(delivery["radar_view_model"]["auto_open_in_gui_dialog"])

    def test_advisory_only_plan_suppresses_regex_on_objective(self) -> None:
        objective = "Open nowCOAST radar for the hurricane track"
        with patch("api.argus_storm_report.fetch_nhc_current_storms", return_value=([], True)):
            delivery = build_gulf_storm_delivery(objective, delivery_presentation="text_only")
        self.assertFalse(delivery["radar_view_model"]["auto_open_in_gui_dialog"])

    def test_native_plan_adapter_carries_presentation(self) -> None:
        plan = native_plan_to_agent_plan(
            {
                "read_objective": "Gulf tropical cyclone tracking for owner",
                "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                "allowed_read_tools": ["weather_read"],
                "delivery_presentation": "gulf_storm_tracking_map",
                "owner_request_verbatim": "trackin map for the hurricane",
                "provenance": "native_gpt_json_final",
            }
        )
        self.assertEqual(plan["delivery_presentation"], "gulf_storm_tracking_map")
        self.assertIn("trackin map", plan["owner_request_verbatim"])

    def test_native_governed_storm_path_from_session(self) -> None:
        class S:
            session_id = "13bebbcf7cfe"

        sess = S()
        setattr(
            sess,
            ENVELOPE_ATTR,
            {
                "inference_tier": "ordinary",
                "gpt_planning": {
                    "provenance": "native_gpt_json_final",
                    "read_objective": "Gulf tropical cyclone tracking read",
                    "weather_operation": "gulf_storm_tracking",
                    "delivery_presentation": "gulf_storm_tracking_map",
                    "owner_request_verbatim": "trackin map for the hurricane",
                    "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                    "allowed_read_tools": ["weather_read"],
                },
            },
        )

        with patch("api.models.get_session", return_value=sess), patch(
            "api.argus_storm_report.fetch_nhc_current_storms",
            return_value=([], True),
        ):
            out = native_governed_storm_pa_response(
                "13bebbcf7cfe",
                "Gulf tropical cyclone tracking read",
                correlation_id="corr-1",
                request_started=0.0,
            )
        self.assertIsNotNone(out)
        self.assertTrue(out["radar_view_model"]["auto_open_in_gui_dialog"])
        self.assertEqual(out.get("delivery_presentation"), "gulf_storm_tracking_map")

    def test_direct_read_uses_read_objective_not_user_paraphrase(self) -> None:
        class S:
            session_id = "sess-x"

        setattr(
            S,
            ENVELOPE_ATTR,
            {
                "bound_request_id": "req-9",
                "inference_tier": "ordinary",
                "gpt_planning": {
                    "provenance": "native_gpt_json_final",
                    "read_objective": "plan objective for PA",
                    "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                    "allowed_read_tools": ["weather_read"],
                    "weather_operation": "gulf_storm_tracking",
                    "delivery_presentation": "gulf_storm_tracking_map",
                },
            },
        )

        with patch("api.argus_route.argus_pa_core_enabled", return_value=True), patch(
            "api.argus_route.try_argus_pa_core",
            return_value={"handled": True, "ok": True, "reply": "ok"},
        ) as pa:
            try_direct_governed_read(S(), "user said trackin map", session_id="sess-x")
        pa.assert_called_once_with("plan objective for PA", session_id="sess-x")


    def test_gulf_storm_pa_response_sets_argus_voice(self) -> None:
        with patch("api.argus_storm_report.fetch_nhc_current_storms", return_value=([], True)):
            out = build_gulf_storm_pa_response(
                "Gulf storm read",
                correlation_id="c-1",
                delivery_presentation="gulf_storm_tracking_map",
            )
        self.assertEqual(out.get("voice_personality"), "argus")
        self.assertEqual(out.get("dialog_speaker"), "argus")
        self.assertTrue(out.get("argus_response"))
        self.assertEqual(out.get("tts_voice_id"), "rvugSNzdY0NcpG2PKe4B")
        self.assertIn("A.R.G.U.S.", out.get("reply") or "")

    def test_delivery_personality_calendar_plan_is_biggy(self) -> None:
        plan = {
            "read_objective": "Owner schedule today",
            "allowed_read_tools": ["calendar_read"],
            "calendar_window": {"timezone": "America/Chicago"},
            "delivery_presentation": "text_only",
        }
        self.assertEqual(governed_delivery_personality_from_planning(plan), "biggy")
        routed = {"transport": "jarvis_ii_pa_core", "calendar_evidence": {"outcome": "clear"}}
        self.assertEqual(governed_delivery_personality_from_routed(routed), "biggy")

    def test_partial_nhc_failure_keeps_map_action(self) -> None:
        objective = "Neutral Gulf tropical cyclone read for owner session"
        with patch("api.argus_storm_report.fetch_nhc_current_storms", return_value=([], True)):
            delivery = build_gulf_storm_delivery(
                objective,
                delivery_presentation="gulf_storm_tracking_map",
            )
        self.assertTrue(delivery["radar_view_model"]["auto_open_in_gui_dialog"])
        self.assertTrue(delivery.get("map_layer_ok"))
        self.assertFalse(delivery.get("advisory_verified"))
        self.assertEqual(delivery["weather_briefing"]["outcome"], "unreachable")


if __name__ == "__main__":
    unittest.main()
