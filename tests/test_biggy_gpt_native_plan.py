"""Native JSON plan parsing (not user-text wrapping)."""

from __future__ import annotations

import unittest

from api.biggy_gpt_native_plan import extract_native_governed_plan_from_final


class NativeJsonPlanTests(unittest.TestCase):
    def test_rejects_user_text_without_json(self) -> None:
        self.assertIsNone(extract_native_governed_plan_from_final("Read my calendar today\nAGENT_TURN"))

    def test_accepts_native_json_plus_agent_turn(self) -> None:
        plan = {
            "read_objective": "List today calendar entries read-only",
            "structured_intent": {"kind": "calendar_daily_agenda", "needs_evidence": True, "write_requested": False},
            "allowed_read_tools": ["calendar_read"],
            "calendar_window": {
                "time_min": "2026-10-08T05:00:00-05:00",
                "time_max": "2026-10-09T05:00:00-05:00",
                "timezone": "America/Chicago",
                "expression": "today",
            },
        }
        import json

        text = json.dumps(plan) + "\nAGENT_TURN"
        out = extract_native_governed_plan_from_final(text)
        self.assertIsNotNone(out)
        self.assertEqual(out["provenance"], "native_gpt_json_final")
        self.assertEqual(out["calendar_window"]["timezone"], "America/Chicago")
        self.assertNotEqual(out["read_objective"], "Read my calendar today")

    def test_incidental_120b_in_question_not_heavy(self) -> None:
        from api.biggy_gpt_governed_bridge import heavy_inference_tier_requested

        self.assertFalse(heavy_inference_tier_requested("why are you using 120b for this?"))


    def test_plain_agent_turn_still_handoff(self) -> None:
        from api.biggy_gpt_native_plan import is_governed_handoff_reply

        self.assertTrue(is_governed_handoff_reply("AGENT_TURN"))


if __name__ == "__main__":
    unittest.main()
