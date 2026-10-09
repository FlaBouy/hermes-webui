"""Governed bridge: native plan receipts, handoff consume, envelope scope."""

from __future__ import annotations

import json
import hashlib
import tempfile
import unittest
from pathlib import Path

from api.biggy_gpt import QUALIFIED_RECEIVER
from api.biggy_gpt_governed_bridge import (
    ENVELOPE_ATTR,
    envelope_from_native_receipt,
    enrich_pa_core_payload,
    finalize_handoff_for_governed_run,
    record_pending_gpt_handoff,
)
from api.native_gpt_entry import complete_sync_governed_handoff
from api.biggy_gpt_governed_plan import DYNAMIC_TOOL_SPEC


class GovernedBridgeTests(unittest.TestCase):
    def test_dynamic_tool_spec_uses_input_schema(self) -> None:
        self.assertEqual(DYNAMIC_TOOL_SPEC.get("type"), "function")
        self.assertIn("inputSchema", DYNAMIC_TOOL_SPEC)
        self.assertNotIn("parameters", DYNAMIC_TOOL_SPEC)

    def test_finalize_blocks_when_plan_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            scope = "biggy:s1"
            sh = hashlib.sha256(scope.encode()).hexdigest()
            store = {
                "receiver": QUALIFIED_RECEIVER,
                "requests": {
                    "req-a": {
                        "state": "completed",
                        "reply": "AGENT_TURN",
                        "handoff_consumed": False,
                        "scope_hash": sh,
                        "native_thread_id": "thread-native-1",
                    }
                },
            }
            (state / "conversation.json").write_text(json.dumps(store), encoding="utf-8")
            (state / "conversation.lock").write_text("{}", encoding="utf-8")

            class S:
                pass

            s = S()
            record_pending_gpt_handoff(
                s,
                request_id="req-a",
                conversation_scope=scope,
                user_message="must not become plan",
                delivery_state="agent_turn",
            )
            out = finalize_handoff_for_governed_run(s, "must not become plan", state_dir=state)
            self.assertFalse(out.get("ok"))
            self.assertEqual(out.get("status"), "native_governed_plan_missing")
            self.assertTrue(hasattr(s, "_gpt_governed_handoff_pending"))

    def test_enrich_rejects_cross_request(self) -> None:
        class S:
            _gpt_pa_plan_envelope = {
                "bound_request_id": "req-a",
                "gpt_planning": {"handoff_request_id": "req-a", "read_objective": "native"},
            }

        payload = {"objective": "x"}
        same = enrich_pa_core_payload(payload, S(), handoff_request_id="req-a")
        self.assertIn("gpt_planning", same)
        with self.assertRaises(ValueError):
            enrich_pa_core_payload(payload, S(), handoff_request_id="req-b")


    def test_envelope_preserves_presentation_and_weather(self) -> None:
        row = {
            "request_id": "req-map",
            "scope_hash": "sh",
            "native_thread_id": "thread-1",
            "native_turn_id": "turn-1",
            "response_id": "resp-1",
        }
        plan = {
            "read_objective": "Gulf tropical cyclone tracking read",
            "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
            "allowed_read_tools": ["weather_read"],
            "delivery_presentation": "gulf_storm_tracking_map",
            "weather_operation": "gulf_storm_tracking",
            "weather_parameters": {"region": "gulf_of_mexico"},
            "owner_request_verbatim": "trackin map for the hurricane",
            "provenance": "native_gpt_json_final",
        }
        env = envelope_from_native_receipt(row, plan)
        gp = env["gpt_planning"]
        self.assertEqual(gp["delivery_presentation"], "gulf_storm_tracking_map")
        self.assertEqual(gp["weather_operation"], "gulf_storm_tracking")
        self.assertEqual(gp["weather_parameters"]["region"], "gulf_of_mexico")
        self.assertIn("trackin map", gp["owner_request_verbatim"])


    def test_complete_sync_detects_verified_unavailable_envelope(self) -> None:
        class S:
            session_id = "s1"

        s = S()
        record_pending_gpt_handoff(
            s,
            request_id="req-down",
            conversation_scope="biggy:s1",
            user_message="storm map",
            delivery_state="provider_unavailable",
            gpt_fallback_reason="gpt_readiness_timeout",
        )
        out = complete_sync_governed_handoff(s, "storm map", request_id="req-down")
        self.assertEqual(out.get("delivery_state"), "provider_unavailable")
        self.assertFalse(out.get("ok", True))
        env = getattr(s, ENVELOPE_ATTR, None)
        self.assertIsInstance(env, dict)
        self.assertTrue(env.get("gpt_primary_unavailable"))


if __name__ == "__main__":
    unittest.main()
