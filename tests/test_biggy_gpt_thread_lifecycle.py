"""Native app-server thread attach: fresh thread vs resume vs orphan recovery."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from api.biggy_gpt import QUALIFIED_RECEIVER, request_gpt_reply
from api.biggy_gpt_governed_plan import GOVERNED_NATIVE_PLAN_TURN_APPENDIX

# Routing-only FakeRpc has no events; avoid production 55s completion wait.
_ROUTING_TEST_DEADLINE = 0.01


class _FakeRpc:
    def __init__(
        self,
        *,
        resume_errors: dict[str, Exception] | None = None,
        resume_ok: set[str] | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.events: list[dict] = []
        self.resume_errors = resume_errors or {}
        self.resume_ok = resume_ok or set()
        self._turn_seq = 0

    def call(self, method: str, params: dict, seconds: int = 10) -> dict:
        self.calls.append((method, params))
        if method == "account/rateLimits/read":
            return {}
        if method == "thread/start":
            return {"thread": {"id": "thread-fresh-1"}, "model": "gpt-test"}
        if method == "thread/resume":
            tid = str(params.get("threadId") or "")
            if tid in self.resume_errors:
                raise self.resume_errors[tid]
            if self.resume_ok and tid not in self.resume_ok:
                raise RuntimeError(json.dumps({"code": -32600, "message": "no rollout found for thread"}))
            return {"thread": {"id": tid}, "model": "gpt-resumed"}
        if method == "turn/start":
            self._turn_seq += 1
            return {"turn": {"id": f"turn-{self._turn_seq}"}}
        if method == "thread/turns/list":
            return {"data": []}
        raise AssertionError(f"unexpected rpc call {method}")

    def read(self, deadline: float) -> dict:
        raise TimeoutError("no events in test")

    def write(self, obj: dict) -> None:
        pass

    def close(self) -> None:
        pass


def _messages() -> list[dict]:
    return [{"role": "user", "content": "track the gulf storm map"}]


def _scope_hash(scope: str) -> str:
    return __import__("hashlib").sha256(scope.encode()).hexdigest()


def _write_store(state_dir: Path, scope: str, store: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "conversation.json").write_text(json.dumps(store), encoding="utf-8")


class BiggyGptThreadLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp.name)
        self.scope = "biggy:sess-live-1"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_fresh_thread_skips_resume_before_first_turn(self, _enabled: Any) -> None:
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {},
                "scopes": {},
            },
        )
        rpc = _FakeRpc()
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            out = request_gpt_reply(
                _messages(),
                request_id="req-fresh",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        methods = [m for m, _ in rpc.calls]
        self.assertIn("thread/start", methods)
        self.assertNotIn("thread/resume", methods)
        self.assertIn("turn/start", methods)
        start_params = next(params for method, params in rpc.calls if method == "thread/start")
        self.assertIn("dynamicTools", start_params)
        self.assertIn(GOVERNED_NATIVE_PLAN_TURN_APPENDIX, start_params["developerInstructions"])
        self.assertEqual(out.get("delivery_state"), "delivery_uncertain")
        turn_params = next(params for method, params in rpc.calls if method == "turn/start")
        turn_text = turn_params["input"][0]["text"]
        self.assertIn("calendar_window", turn_text)
        self.assertIn(GOVERNED_NATIVE_PLAN_TURN_APPENDIX, turn_text)

    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_existing_thread_with_rollout_resumes(self, _enabled: Any) -> None:
        sh = _scope_hash(self.scope)
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {},
                "scopes": {sh: {"state": "ready", "receiver": "thread-existing-9", "model": "gpt-old"}},
            },
        )
        rpc = _FakeRpc(resume_ok={"thread-existing-9"})
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            request_gpt_reply(
                _messages(),
                request_id="req-resume",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        methods = [m for m, _ in rpc.calls]
        self.assertEqual(methods.count("thread/start"), 0)
        self.assertIn("thread/resume", methods)
        self.assertIn("turn/start", methods)
        resume_params = next(params for method, params in rpc.calls if method == "thread/resume")
        self.assertNotIn("dynamicTools", resume_params)
        self.assertIn(GOVERNED_NATIVE_PLAN_TURN_APPENDIX, resume_params["developerInstructions"])
        turn_params = next(params for method, params in rpc.calls if method == "turn/start")
        turn_text = turn_params["input"][0]["text"]
        self.assertIn("calendar_window", turn_text)
        self.assertIn(GOVERNED_NATIVE_PLAN_TURN_APPENDIX, turn_text)

    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_orphan_binding_recovers_with_zero_request_rows(self, _enabled: Any) -> None:
        sh = _scope_hash(self.scope)
        orphan = "01a11ca3-2840-7ff3-8ab2-6e149dda6c06"
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {},
                "scopes": {sh: {"state": "ready", "receiver": orphan}},
            },
        )
        rpc = _FakeRpc(
            resume_errors={
                orphan: RuntimeError(
                    json.dumps({"code": -32600, "message": f"no rollout found for thread id{orphan}"})
                )
            }
        )
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            request_gpt_reply(
                _messages(),
                request_id="req-orphan",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        methods = [m for m, _ in rpc.calls]
        self.assertEqual(methods.count("thread/resume"), 1)
        self.assertEqual(methods.count("thread/start"), 1)
        start_idx = methods.index("thread/start")
        self.assertNotIn("thread/resume", methods[start_idx + 1 :])

    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_generic_32600_does_not_start_replacement_thread(self, _enabled: Any) -> None:
        sh = _scope_hash(self.scope)
        orphan = "thread-orphan-1"
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {},
                "scopes": {sh: {"state": "ready", "receiver": orphan}},
            },
        )
        rpc = _FakeRpc(
            resume_errors={orphan: RuntimeError(json.dumps({"code": -32600, "message": "Invalid Request"}))}
        )
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            out = request_gpt_reply(
                _messages(),
                request_id="req-generic",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        self.assertEqual(out.get("delivery_state"), "gpt_thread_resume_failed")
        self.assertEqual(sum(1 for m, _ in rpc.calls if m == "thread/start"), 0)

    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_acknowledged_completed_row_blocks_orphan_recovery(self, _enabled: Any) -> None:
        sh = _scope_hash(self.scope)
        orphan = "thread-old-1"
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {
                    "req-done": {
                        "request_id": "req-done",
                        "scope_hash": sh,
                        "state": "completed",
                        "history_acknowledged": True,
                        "native_thread_id": orphan,
                        "input_hash": "x",
                    }
                },
                "scopes": {sh: {"state": "ready", "receiver": orphan}},
            },
        )
        rpc = _FakeRpc(
            resume_errors={
                orphan: RuntimeError(json.dumps({"code": -32600, "message": "no rollout found for thread"}))
            }
        )
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            out = request_gpt_reply(
                _messages(),
                request_id="req-new",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        self.assertEqual(out.get("delivery_state"), "gpt_thread_resume_failed")
        self.assertEqual(sum(1 for m, _ in rpc.calls if m == "thread/start"), 0)

    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_failed_after_submit_blocks_orphan_recovery(self, _enabled: Any) -> None:
        sh = _scope_hash(self.scope)
        orphan = "thread-failed-1"
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {
                    "req-fail": {
                        "request_id": "req-fail",
                        "scope_hash": sh,
                        "state": "failed",
                        "native_thread_id": orphan,
                        "input_hash": "x",
                    }
                },
                "scopes": {sh: {"state": "ready", "receiver": orphan}},
            },
        )
        rpc = _FakeRpc(
            resume_errors={
                orphan: RuntimeError(json.dumps({"code": -32600, "message": "no rollout found for thread"}))
            }
        )
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            out = request_gpt_reply(
                _messages(),
                request_id="req-new2",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        self.assertEqual(out.get("delivery_state"), "gpt_thread_resume_failed")
        self.assertEqual(sum(1 for m, _ in rpc.calls if m == "thread/start"), 0)

    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_persisted_creating_without_receiver_is_blocked(self, _enabled: Any) -> None:
        sh = _scope_hash(self.scope)
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {},
                "scopes": {sh: {"state": "creating"}},
            },
        )
        rpc = _FakeRpc()
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            out = request_gpt_reply(
                _messages(),
                request_id="req-blocked",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        self.assertEqual(out.get("delivery_state"), "receiver_creation_uncertain")
        self.assertEqual([m for m, _ in rpc.calls if m != "account/rateLimits/read"], [])


    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_thread_start_timeout_leaves_creating_and_blocks_retry(self, _enabled: Any) -> None:
        class _TimeoutStartRpc(_FakeRpc):
            def call(self, method: str, params: dict, seconds: int = 10) -> dict:
                if method == "thread/start":
                    raise TimeoutError("thread/start deadline")
                return super().call(method, params, seconds)

        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {},
                "scopes": {},
            },
        )
        rpc = _TimeoutStartRpc()
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            out1 = request_gpt_reply(
                _messages(),
                request_id="req-timeout-1",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        self.assertEqual(out1.get("delivery_state"), "provider_unavailable")
        self.assertEqual(
            (out1.get("timing") or {}).get("gpt_fallback_reason"),
            "gpt_lane_aborted_before_submit",
        )
        store = json.loads((self.state_dir / "conversation.json").read_text(encoding="utf-8"))
        sh = _scope_hash(self.scope)
        self.assertEqual(store["scopes"][sh]["state"], "creating")
        rpc2 = _FakeRpc()
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc2):
            out2 = request_gpt_reply(
                _messages(),
                request_id="req-timeout-2",
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        self.assertEqual(out2.get("delivery_state"), "receiver_creation_uncertain")
        self.assertEqual(sum(1 for m, _ in rpc2.calls if m == "thread/start"), 0)

    def test_fresh_start_persists_creating_before_thread_start(self) -> None:
        from api.biggy_gpt import _attach_native_thread_for_turn

        sh = _scope_hash(self.scope)
        path = self.state_dir / "conversation.json"
        store = {
            "receiver": QUALIFIED_RECEIVER,
            "scope": self.scope,
            "requests": {},
            "scopes": {},
        }
        _write_store(self.state_dir, self.scope, store)
        seen_creating_before_start = False

        class _SpyRpc(_FakeRpc):
            def call(self, method: str, params: dict, seconds: int = 10) -> dict:
                nonlocal seen_creating_before_start
                if method == "thread/start":
                    on_disk = json.loads(path.read_text(encoding="utf-8"))
                    if on_disk.get("scopes", {}).get(sh, {}).get("state") == "creating":
                        seen_creating_before_start = True
                return super().call(method, params, seconds)

        rpc = _SpyRpc()
        receiver, binding = _attach_native_thread_for_turn(
            rpc,
            store,
            path,
            sh,
            expect_governed_plan=True,
            request_id="req-creating-proof",
        )
        self.assertTrue(seen_creating_before_start)
        self.assertEqual(receiver, "thread-fresh-1")
        self.assertEqual(binding.get("state"), "ready")


if __name__ == "__main__":
    unittest.main()
