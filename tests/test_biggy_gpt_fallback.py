"""GPT primary fallback classification (provider vs routing vs governed handoff)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from api.biggy_gpt import _provider_unavailable, _routing_error, request_gpt_reply


class BiggyGptFallbackTests(unittest.TestCase):
    def test_provider_unavailable_sets_governed_handoff(self) -> None:
        row = _provider_unavailable("req-1", "gpt_readiness_timeout")
        self.assertTrue(row.get("agent_handoff"))
        self.assertEqual(row.get("delivery_state"), "provider_unavailable")
        self.assertEqual(row["timing"]["gpt_fallback_reason"], "gpt_readiness_timeout")

    def test_routing_error_is_not_local_fallback(self) -> None:
        row = _routing_error("req-2", "gpt_readiness_refused", "refused")
        self.assertNotIn("agent_handoff", row)
        self.assertEqual(row.get("delivery_state"), "gpt_readiness_refused")

    @patch.dict("os.environ", {"BIGGY_GPT_PRIMARY": "1"}, clear=False)
    def test_readiness_timeout_returns_provider_unavailable_not_none(self) -> None:
        rpc = MagicMock()
        rpc.call.side_effect = TimeoutError("deadline")

        def factory():
            return rpc

        with patch("api.biggy_gpt_rpc.Rpc", factory), patch(
            "api.biggy_gpt.fcntl.flock", return_value=None
        ), patch("api.biggy_gpt.os.open", return_value=1), patch("api.biggy_gpt.os.close"), patch(
            "pathlib.Path.read_text", return_value='{"receiver":"01a11b49-4ade-7f23-b804-13d42b2a33a5","requests":{}}'
        ), patch("api.biggy_gpt._save"):
            result = request_gpt_reply(
                [{"role": "user", "content": "hi"}],
                request_id="req-timeout",
                state_dir=__import__("pathlib").Path("/tmp/biggy-gpt-test-state"),
                rpc_factory=factory,
                conversation_scope="biggy:test",
            )
        self.assertIsNotNone(result)
        self.assertEqual(result.get("delivery_state"), "provider_unavailable")
        self.assertEqual(result["timing"]["gpt_fallback_reason"], "gpt_readiness_timeout")

    def test_voice_route_documents_provider_handoff(self) -> None:
        voice = (__import__("pathlib").Path(__file__).resolve().parents[1] / "api" / "biggy_voice_route.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('state == "provider_unavailable"', voice)
        self.assertNotIn("GPT unavailable before submission", voice)


if __name__ == "__main__":
    unittest.main()
