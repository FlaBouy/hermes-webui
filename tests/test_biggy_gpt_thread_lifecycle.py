"""Native app-server thread attach: fresh thread vs resume vs orphan recovery."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from api.biggy_gpt import (
    QUALIFIED_RECEIVER,
    _attempt_active_writer_fork_recovery,
    _read_native_latest_turn,
    _rpc_error_is_active_writer,
    request_gpt_reply,
)
from api.biggy_gpt_governed_plan import GOVERNED_NATIVE_PLAN_TURN_APPENDIX

# Routing-only FakeRpc has no events; avoid production 55s completion wait.
_ROUTING_TEST_DEADLINE = 0.01


class _FakeRpc:
    def __init__(
        self,
        *,
        resume_errors: dict[str, Exception] | None = None,
        resume_ok: set[str] | None = None,
        fork_child: str = "thread-fork-child-1",
        native_latest_turn: dict[str, tuple[str, str]] | None = None,
        native_chronological_read: dict[str, list[tuple[str, str]]] | None = None,
        native_list_desc: dict[str, list[tuple[str, str]]] | None = None,
        fork_returns_parent: bool = False,
    ) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.events: list[dict] = []
        self.resume_errors = resume_errors or {}
        self.resume_ok = resume_ok or set()
        self.fork_child = fork_child
        self.native_latest_turn = native_latest_turn or {}
        self.native_chronological_read = native_chronological_read or {}
        self.native_list_desc = native_list_desc or {}
        self.fork_returns_parent = fork_returns_parent
        self._turn_seq = 0

    def call(self, method: str, params: dict, seconds: int = 10) -> dict:
        self.calls.append((method, params))
        if method == "account/rateLimits/read":
            return {}
        if method == "thread/start":
            return {"thread": {"id": "thread-fresh-1"}, "model": "gpt-test"}
        if method == "thread/read":
            tid = str(params.get("threadId") or "")
            if not params.get("includeTurns", True):
                return {"thread": {"id": tid, "status": {"type": "notLoaded"}}}
            chron = self.native_chronological_read.get(tid)
            if chron:
                return {
                    "thread": {
                        "turns": [{"id": turn_id, "status": status} for turn_id, status in chron],
                    }
                }
            pin = self.native_latest_turn.get(tid)
            if pin:
                return {"thread": {"turns": [{"id": pin[0], "status": pin[1]}]}}
            return {"thread": {"turns": []}}
        if method == "thread/fork":
            parent = str(params.get("threadId") or "")
            child_id = parent if self.fork_returns_parent else self.fork_child
            return {
                "thread": {"id": child_id, "forkedFromId": parent},
                "model": "gpt-forked",
            }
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
            tid = str(params.get("threadId") or "")
            if str(params.get("sortDirection") or "").lower() != "desc":
                raise AssertionError(f"thread/turns/list must use sortDirection desc, got {params!r}")
            desc = self.native_list_desc.get(tid)
            if desc:
                return {"data": [{"id": turn_id, "status": status} for turn_id, status in desc]}
            pin = self.native_latest_turn.get(tid)
            if pin:
                return {"data": [{"id": pin[0], "status": pin[1]}]}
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
    def test_root_live_active_writer_is_pre_submit_busy_not_provider(self, _enabled: Any) -> None:
        fixture = json.loads(
            (Path(__file__).resolve().parent / "fixtures" / "root_live_active_writer_20261009.json").read_text(
                encoding="utf-8"
            )
        )
        thread_id = str(fixture["thread_id"])
        request_id = str(fixture["request_ids"][0])
        rpc_err = RuntimeError(str(fixture["rpc_runtime_error"]))
        sh = _scope_hash(self.scope)
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {},
                "scopes": {sh: {"state": "ready", "receiver": thread_id}},
            },
        )
        rpc = _FakeRpc(resume_errors={thread_id: rpc_err})
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            out = request_gpt_reply(
                _messages(),
                request_id=request_id,
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        self.assertEqual(out.get("delivery_state"), "gpt_native_thread_busy")
        self.assertNotEqual(out.get("delivery_state"), "provider_unavailable")
        self.assertFalse(out.get("agent_handoff"))
        self.assertIn("Nothing was submitted", out.get("reply") or "")
        timing = out.get("timing") if isinstance(out.get("timing"), dict) else {}
        self.assertFalse(timing.get("native_journal_submission", True))
        store = json.loads((self.state_dir / "conversation.json").read_text(encoding="utf-8"))
        self.assertNotIn(request_id, store.get("requests", {}))

    @patch("api.biggy_gpt.enabled", return_value=True)
    def test_active_writer_fork_recovery_preserves_scope_and_submits(self, _enabled: Any) -> None:
        fixture = json.loads(
            (Path(__file__).resolve().parent / "fixtures" / "root_live_active_writer_20261009.json").read_text(
                encoding="utf-8"
            )
        )
        thread_id = str(fixture["thread_id"])
        request_id = "req-fork-recovery-1"
        last_turn = "01a11f8c-turn-completed"
        sh = _scope_hash(self.scope)
        busy = RuntimeError(str(fixture["rpc_runtime_error"]))
        child = "thread-fork-child-live"
        _write_store(
            self.state_dir,
            self.scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "scope": self.scope,
                "requests": {
                    "3c2a16dd-933f-4d2c-b1a7-8d77e3651ba9": {
                        "request_id": "3c2a16dd-933f-4d2c-b1a7-8d77e3651ba9",
                        "scope_hash": sh,
                        "state": "completed",
                        "history_acknowledged": True,
                        "native_thread_id": thread_id,
                        "native_turn_id": last_turn,
                        "input_hash": "x",
                    }
                },
                "scopes": {sh: {"state": "ready", "receiver": thread_id}},
            },
        )
        chron = [(last_turn, "completed"), ("01a11dad-df2f-7ed1-a74b-53259d647c76", "completed")]
        rpc = _FakeRpc(
            resume_errors={thread_id: busy},
            resume_ok={child},
            fork_child=child,
            native_chronological_read={thread_id: list(reversed(chron))},
            native_list_desc={thread_id: chron},
        )
        with patch("api.biggy_gpt_rpc.Rpc", return_value=rpc):
            request_gpt_reply(
                _messages(),
                request_id=request_id,
                state_dir=self.state_dir,
                conversation_scope=self.scope,
                expect_governed_plan=True,
                deadline_seconds=_ROUTING_TEST_DEADLINE,
            )
        self.assertEqual(sum(1 for m, _ in rpc.calls if m == "thread/fork"), 1)
        fork_params = [p for m, p in rpc.calls if m == "thread/fork"][0]
        self.assertEqual(fork_params.get("threadId"), thread_id)
        self.assertEqual(fork_params.get("lastTurnId"), last_turn)
        store = json.loads((self.state_dir / "conversation.json").read_text(encoding="utf-8"))
        self.assertEqual(store["scopes"][sh]["receiver"], child)
        self.assertEqual(store["scopes"][sh].get("forked_from"), thread_id)
        self.assertIn(request_id, store["requests"])

    def test_read_native_latest_uses_desc_list_not_chronological_read_first(self) -> None:
        fixture = json.loads(
            (
                Path(__file__).resolve().parent
                / "fixtures"
                / "root_native_thread_read_chronological_20261009.json"
            ).read_text(encoding="utf-8")
        )
        thread_id = str(fixture["thread_id"])
        newest = str(fixture["newest_turn_id"])
        oldest = str(fixture["chronological_turns"][0]["id"])
        chron = [(str(t["id"]), str(t["status"])) for t in fixture["chronological_turns"]]
        desc = [(str(t["id"]), str(t["status"])) for t in fixture["desc_list_turns"]]
        rpc = _FakeRpc(native_chronological_read={thread_id: chron}, native_list_desc={thread_id: desc})
        turn_id, status = _read_native_latest_turn(rpc, thread_id)
        self.assertEqual(turn_id, newest)
        self.assertNotEqual(turn_id, oldest)
        self.assertEqual(status, "completed")
        list_calls = [p for m, p in rpc.calls if m == "thread/turns/list"]
        self.assertEqual(len(list_calls), 1)
        read_with_turns = [
            p for m, p in rpc.calls if m == "thread/read" and p.get("includeTurns") is not False
        ]
        self.assertEqual(read_with_turns, [])

    def test_rpc_active_writer_requires_32600_and_bound_thread_id(self) -> None:
        fixture = json.loads(
            (Path(__file__).resolve().parent / "fixtures" / "root_live_active_writer_20261009.json").read_text(
                encoding="utf-8"
            )
        )
        thread_id = str(fixture["thread_id"])
        good = RuntimeError(str(fixture["rpc_runtime_error"]))
        self.assertTrue(_rpc_error_is_active_writer(good, thread_id))
        generic = RuntimeError('{"code": -32600, "message": "thread already has an active writer"}')
        self.assertFalse(_rpc_error_is_active_writer(generic, thread_id))
        loose = RuntimeError("thread already has an active writer")
        self.assertFalse(_rpc_error_is_active_writer(loose, thread_id))

    def test_fork_refused_when_native_latest_differs_from_journal(self) -> None:
        fixture = json.loads(
            (Path(__file__).resolve().parent / "fixtures" / "root_live_active_writer_20261009.json").read_text(
                encoding="utf-8"
            )
        )
        thread_id = str(fixture["thread_id"])
        journal_turn = "01a11f8c-turn-completed"
        sh = _scope_hash(self.scope)
        store = {
            "receiver": QUALIFIED_RECEIVER,
            "requests": {
                "done-1": {
                    "request_id": "done-1",
                    "scope_hash": sh,
                    "state": "completed",
                    "history_acknowledged": True,
                    "native_thread_id": thread_id,
                    "native_turn_id": journal_turn,
                    "input_hash": "x",
                }
            },
            "scopes": {sh: {"state": "ready", "receiver": thread_id}},
        }
        rpc = _FakeRpc(
            native_list_desc={thread_id: [("newer-turn-on-disk", "completed")]},
            native_chronological_read={thread_id: [("01a11dad-df2f-7ed1-a74b-53259d647c76", "completed")]},
        )
        path = self.state_dir / "conversation.json"
        _write_store(self.state_dir, self.scope, store)
        binding = store["scopes"][sh]
        self.assertIsNone(
            _attempt_active_writer_fork_recovery(
                rpc,
                store,
                path,
                sh,
                binding,
                expect_governed_plan=True,
                request_id="req-mismatch",
            )
        )
        self.assertEqual(sum(1 for m, _ in rpc.calls if m == "thread/fork"), 0)

    def test_fork_parent_id_response_marks_creation_uncertain(self) -> None:
        fixture = json.loads(
            (Path(__file__).resolve().parent / "fixtures" / "root_live_active_writer_20261009.json").read_text(
                encoding="utf-8"
            )
        )
        thread_id = str(fixture["thread_id"])
        last_turn = "01a11f8c-turn-completed"
        sh = _scope_hash(self.scope)
        store = {
            "receiver": QUALIFIED_RECEIVER,
            "requests": {
                "done-1": {
                    "request_id": "done-1",
                    "scope_hash": sh,
                    "state": "completed",
                    "history_acknowledged": True,
                    "native_thread_id": thread_id,
                    "native_turn_id": last_turn,
                    "input_hash": "x",
                }
            },
            "scopes": {sh: {"state": "ready", "receiver": thread_id}},
        }
        rpc = _FakeRpc(
            native_list_desc={thread_id: [(last_turn, "completed")]},
            fork_returns_parent=True,
        )
        path = self.state_dir / "conversation.json"
        _write_store(self.state_dir, self.scope, store)
        binding = store["scopes"][sh]
        self.assertIsNone(
            _attempt_active_writer_fork_recovery(
                rpc,
                store,
                path,
                sh,
                binding,
                expect_governed_plan=True,
                request_id="req-parent-id",
            )
        )
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["scopes"][sh].get("state"), "fork_creation_uncertain")

    def test_active_writer_fork_recovery_refused_when_scope_uncertain(self) -> None:
        fixture = json.loads(
            (Path(__file__).resolve().parent / "fixtures" / "root_live_active_writer_20261009.json").read_text(
                encoding="utf-8"
            )
        )
        thread_id = str(fixture["thread_id"])
        sh = _scope_hash(self.scope)
        store = {
            "receiver": QUALIFIED_RECEIVER,
            "requests": {
                "open-1": {
                    "request_id": "open-1",
                    "scope_hash": sh,
                    "state": "accepted",
                    "native_thread_id": thread_id,
                    "input_hash": "x",
                }
            },
            "scopes": {sh: {"state": "ready", "receiver": thread_id}},
        }
        rpc = _FakeRpc()
        path = self.state_dir / "conversation.json"
        _write_store(self.state_dir, self.scope, store)
        binding = store["scopes"][sh]
        out = _attempt_active_writer_fork_recovery(
            rpc,
            store,
            path,
            sh,
            binding,
            expect_governed_plan=True,
            request_id="req-no-fork",
        )
        self.assertIsNone(out)
        self.assertEqual(sum(1 for m, _ in rpc.calls if m == "thread/fork"), 0)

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
