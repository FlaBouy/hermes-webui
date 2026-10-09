"""Native plan -> n8n agent_plan contract."""

from __future__ import annotations

import unittest

from api.pa_core_gpt_plan_adapter import enrich_webhook_body_with_native_plan, native_plan_to_agent_plan


class PaCoreGptPlanAdapterTests(unittest.TestCase):
    def test_maps_calendar_tool(self) -> None:
        plan = native_plan_to_agent_plan(
            {
                "read_objective": "List calendar today",
                "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                "allowed_read_tools": ["calendar_read"],
                "provenance": "native_gpt_json_final",
            }
        )
        self.assertEqual(plan["required_tools"], ["calendar_read"])

    def test_enrich_does_not_wrap_raw_user_text(self) -> None:
        body = {
            "objective": "user typed this",
            "inference_tier": "ordinary",
            "gpt_planning": {
                "read_objective": "native objective",
                "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                "allowed_read_tools": ["mail_read"],
                "provenance": "native_gpt_json_final",
            },
        }
        out = enrich_webhook_body_with_native_plan(body)
        self.assertEqual(out["agent_plan"]["read_objective"], "native objective")
        self.assertEqual(out["requested_tools"], ["gmail_read"])


if __name__ == "__main__":
    unittest.main()
