"""Direct governed read must bypass legacy local planner when native plan present."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from api.governed_direct_read import session_has_native_ordinary_plan, try_direct_governed_read


class DirectGovernedReadTests(unittest.TestCase):
    def test_session_requires_native_provenance(self) -> None:
        class S:
            _gpt_pa_plan_envelope = {
                "inference_tier": "ordinary",
                "gpt_planning": {
                    "provenance": "native_gpt_json_final",
                    "read_objective": "x",
                    "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                    "allowed_read_tools": ["calendar_read"],
                },
            }

        self.assertTrue(session_has_native_ordinary_plan(S()))

    def test_try_direct_calls_pa_not_legacy_agent(self) -> None:
        class S:
            session_id = "sess-1"
            _gpt_pa_plan_envelope = {
                "bound_request_id": "req-1",
                "inference_tier": "ordinary",
                "gpt_planning": {
                    "provenance": "native_gpt_json_final",
                    "read_objective": "read calendar",
                    "handoff_request_id": "req-1",
                    "structured_intent": {"kind": "owner_read", "needs_evidence": True, "write_requested": False},
                    "allowed_read_tools": ["calendar_read"],
                },
            }

        with patch("api.argus_route.argus_pa_core_enabled", return_value=True), patch(
            "api.argus_route.try_argus_pa_core",
            return_value={"handled": True, "ok": True, "reply": "ok", "spoken_text": "ok"},
        ) as pa:
            out = try_direct_governed_read(S(), "read calendar", session_id="sess-1")
        pa.assert_called_once()
        self.assertTrue(out.get("direct_governed_read"))


if __name__ == "__main__":
    unittest.main()
