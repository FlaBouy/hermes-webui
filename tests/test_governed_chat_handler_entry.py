"""Handler-level contracts: map fields preserved; sync GPT before direct read."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from api.governed_presentation import (
    attach_presentation_fields,
    governed_delivery_personality_from_planning,
    package_direct_governed_read_for_start_run,
    resolve_performing_personality,
)
from api.native_gpt_entry import execute_sync_composer_gpt_primary_turn

OWNER_MAP_ASK = (
    "Argus, I asked for a trackin map for the hurricane, not a damn advisory"
)

RADAR_VM = {
    "schema": "argus.nowcoast_view_model.v1",
    "available": True,
    "auto_open_in_gui_dialog": True,
}


class GovernedChatHandlerEntryTests(unittest.TestCase):
    def test_start_run_producer_preserves_map_fields(self) -> None:
        session = SimpleNamespace(session_id="13bebbcf7cfe")
        direct = {
            "handled": True,
            "ok": True,
            "reply": "**A.R.G.U.S.:** Gulf briefing",
            "spoken_text": "Gulf briefing",
            "correlation_id": "corr-map-1",
            "transport": "gulf_storm_direct_nhc",
            "radar_view_model": RADAR_VM,
            "delivery_presentation": "gulf_storm_tracking_map",
            "native_plan_provenance": "native_gpt_json_final",
            "governed_handoff_request_id": "req-1",
            "owner_request_verbatim": OWNER_MAP_ASK,
            "weather_parameters": {"region": "gulf_of_mexico"},
        }
        payload = package_direct_governed_read_for_start_run(session, direct)
        self.assertTrue(payload["radar_view_model"]["auto_open_in_gui_dialog"])
        self.assertEqual(payload["delivery_presentation"], "gulf_storm_tracking_map")
        self.assertEqual(payload["governed_handoff_request_id"], "req-1")
        self.assertEqual(payload["voice_personality"], "argus")
        self.assertEqual(payload["dialog_speaker"], "argus")

    def test_start_run_calendar_governed_read_stays_biggy_speaker(self) -> None:
        session = SimpleNamespace(session_id="13bebbcf7cfe")
        direct = {
            "handled": True,
            "ok": True,
            "reply": "You have one event today.",
            "spoken_text": "You have one event today.",
            "correlation_id": "corr-cal-1",
            "transport": "jarvis_ii_pa_core",
            "delivery_presentation": "text_only",
            "calendar_evidence": {"outcome": "conflicts", "event_count": 1},
        }
        payload = package_direct_governed_read_for_start_run(session, direct)
        self.assertEqual(payload["voice_personality"], "biggy")
        self.assertEqual(payload["dialog_speaker"], "biggy")

    def test_attach_presentation_fields_carries_performer_and_tts_metadata(self) -> None:
        target: dict = {}
        routed = {
            "voice_personality": "argus",
            "tts_engine": "elevenlabs",
            "tts_voice_id": "voice-1",
            "tts_voice_profile": "argus_alistar",
            "delivery_presentation": "gulf_storm_tracking_map",
            "radar_view_model": RADAR_VM,
        }
        attach_presentation_fields(target, routed)
        self.assertEqual(target["assistant_identity"], "argus")
        self.assertEqual(target["tts_voice_profile"], "argus_alistar")
        self.assertEqual(resolve_performing_personality(routed, fallback="biggy"), "argus")

    def test_calendar_native_plan_personality_is_biggy_legacy_pa_core_is_argus(self) -> None:
        cal_plan = {
            "allowed_read_tools": ["calendar_read"],
            "structured_intent": {"kind": "calendar_daily_agenda"},
            "delivery_presentation": "text_only",
        }
        self.assertEqual(governed_delivery_personality_from_planning(cal_plan), "biggy")
        self.assertEqual(governed_delivery_personality_from_planning(None, legacy_pa_core=True), "argus")

    def test_sync_argus_map_calls_gpt_before_direct_read(self) -> None:
        session = SimpleNamespace(session_id="13bebbcf7cfe", profile="biggy", messages=[])
        call_order: list[str] = []
        plan = {
            "read_objective": "Gulf tropical cyclone tracking",
            "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
            "allowed_read_tools": ["weather_read"],
            "weather_operation": "gulf_storm_tracking",
            "delivery_presentation": "gulf_storm_tracking_map",
            "owner_request_verbatim": OWNER_MAP_ASK,
            "weather_parameters": {"region": "gulf_of_mexico"},
        }

        def _gpt_reply(*_a, **_k):
            call_order.append("gpt")
            return {
                "delivery_state": "completed",
                "backend": "gpt",
                "reply": json.dumps(plan) + "\nAGENT_TURN",
                "timing": {"request_id": "req-sync-1"},
                "agent_handoff": True,
            }

        def _voice(*_a, **kwargs):
            if kwargs.get("force_local_ordinary_fallback"):
                return {"reply": "local", "delivery_state": "completed", "backend": "local"}
            return _gpt_reply()

        def _complete(_session, _msg, *, request_id=None):
            call_order.append("direct")
            return {
                "ok": True,
                "reply": "map ready",
                "spoken_text": "map ready",
                "radar_view_model": RADAR_VM,
                "delivery_presentation": "gulf_storm_tracking_map",
            }

        with patch("api.native_gpt_entry.composer_gpt_primary_active", return_value=True):
            out = execute_sync_composer_gpt_primary_turn(
                session,
                OWNER_MAP_ASK,
                {"request_id": "req-sync-1"},
                request_id="req-sync-1",
                system_context="",
                voice_personality="argus",
                request_fast_voice_reply=_voice,
                record_pending_gpt_handoff=MagicMock(),
                complete_sync_governed_handoff_fn=_complete,
            )

        self.assertEqual(call_order, ["gpt", "direct"])
        self.assertEqual(out.get("status"), "governed_completed")
        self.assertTrue(out["routed"]["radar_view_model"]["auto_open_in_gui_dialog"])


if __name__ == "__main__":
    unittest.main()
