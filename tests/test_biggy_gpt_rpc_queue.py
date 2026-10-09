"""Rpc.call must queue interleaved server requests (item/tool/call)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from api.biggy_gpt_rpc import Rpc


class RpcQueueTests(unittest.TestCase):
    def test_call_queues_server_request_before_response(self) -> None:
        rpc = Rpc.__new__(Rpc)
        rpc.seq = 0
        rpc.events = []
        rpc.closed = False
        rpc.p = MagicMock()
        rpc.buf = b""
        responses = [
            {"id": 99, "method": "item/tool/call", "params": {"tool": "biggy_governed_read_plan"}},
            {"id": 1, "result": {"turn": {"id": "t1"}}},
        ]

        def fake_read(_deadline):
            return responses.pop(0)

        rpc.read = fake_read
        rpc.write = MagicMock()
        handled = []

        def on_request(obj):
            handled.append(obj)
            return True

        rpc.on_request = on_request
        out = rpc.call("turn/start", {"threadId": "th"}, seconds=1)
        self.assertEqual(out, {"turn": {"id": "t1"}})
        self.assertEqual(len(handled), 1)
        self.assertEqual(handled[0]["method"], "item/tool/call")


if __name__ == "__main__":
    unittest.main()
