"""GPT-primary lane fail-closed vs local fallback."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from api.biggy_voice_route import request_fast_voice_reply


class BiggyGptPrimaryLaneTests(unittest.TestCase):
    def test_disabled_gpt_is_routing_error_not_local(self) -> None:
        with patch("api.biggy_gpt.enabled", return_value=False):
            out = request_fast_voice_reply(
                "hello",
                personality="biggy",
                conversation_scope="biggy:sess-1",
            )
        self.assertEqual(out.get("delivery_state"), "gpt_primary_disabled")
        self.assertEqual(out.get("backend"), "gpt")

    def test_unverified_local_fallback_rejected(self) -> None:
        out = request_fast_voice_reply(
            "hello",
            personality="biggy",
            conversation_scope="biggy:sess-1",
            force_local_ordinary_fallback=True,
            verified_provider_unavailable=False,
        )
        self.assertEqual(out.get("delivery_state"), "fallback_not_verified")


if __name__ == "__main__":
    unittest.main()
