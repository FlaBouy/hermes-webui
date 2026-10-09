"""Route-level GPT primary integration (executable branches)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from api.biggy_gpt import (
    _provider_unavailable,
    _routing_error,
    enabled,
    request_gpt_reply,
    workspace_discussion_receipt,
)
from api.biggy_voice_route import request_fast_voice_reply
from api.workspace_discussion import workspace_fast_voice_route_action, workspace_routing_error_body


class WorkspaceFastVoiceRouteActionTests(unittest.TestCase):
    def test_provider_unavailable_governed_not_routing_error(self) -> None:
        ws = _provider_unavailable("req-marker-001", "gpt_readiness_timeout")
        self.assertEqual(workspace_fast_voice_route_action(ws), "governed_continue")

    def test_local_backend_is_routing_error(self) -> None:
        ws = {"backend": "local", "delivery_state": "completed", "reply": "x"}
        self.assertEqual(workspace_fast_voice_route_action(ws), "routing_error")

    def test_native_plan_missing_is_routing_error_not_governed_continue(self) -> None:
        ws = {"backend": "gpt", "delivery_state": "native_governed_plan_missing", "reply": "AGENT_TURN"}
        self.assertEqual(workspace_fast_voice_route_action(ws), "routing_error")

    def test_native_plan_missing_maps_to_discussion_requires_review(self) -> None:
        request_id = "ee529aa8-ead7-4c1a-8f48-350fc9dd35cd"
        session_id = "sess-workspace-1"
        ws = {
            "backend": "gpt",
            "delivery_state": "native_governed_plan_missing",
            "reply": "",
            "timing": {"delivery_state": "native_governed_plan_missing"},
        }
        body = workspace_routing_error_body(ws, session_id=session_id, request_id=request_id)
        self.assertEqual(body["status"], "discussion_requires_review")
        self.assertEqual(body["session_id"], session_id)
        self.assertEqual(body["request_id"], request_id)

    def test_other_gpt_routing_errors_keep_delivery_state(self) -> None:
        body = workspace_routing_error_body(
            {"backend": "gpt", "delivery_state": "gpt_rpc_binary_missing"},
            session_id="s1",
            request_id="r1",
        )
        self.assertEqual(body["status"], "gpt_rpc_binary_missing")

    def test_active_writer_routing_error_surfaces_pre_submit_contract(self) -> None:
        ws = {
            "backend": "gpt",
            "delivery_state": "gpt_native_thread_busy",
            "reply": "GPT primary is blocked: this conversation thread already has an active writer elsewhere. Nothing was submitted to GPT for this turn.",
            "timing": {"delivery_state": "gpt_native_thread_busy", "native_journal_submission": False},
        }
        body = workspace_routing_error_body(ws, session_id="13bebbcf7cfe", request_id="1348a743-067b-4dc3-a5a0-5351157d7d47")
        self.assertEqual(body["status"], "gpt_native_thread_busy")
        self.assertIs(body.get("native_journal_submission"), False)
        self.assertTrue(body.get("question_retained"))
        self.assertEqual(workspace_fast_voice_route_action(ws), "routing_error")


class WorkspaceDiscussionReceiptTests(unittest.TestCase):
    def _write_store(self, tmp: str, request_id: str, row: dict) -> Path:
        state = Path(tmp)
        (state / "conversation.json").write_text(json.dumps({"requests": {request_id: row}}), encoding="utf-8")
        return state

    def test_native_governed_plan_missing_failed_row_releases_terminal_review(self) -> None:
        request_id = "ee529aa8-ead7-4c1a-8f48-350fc9dd35cd"
        scope = "biggy:sess-cal"
        sh = hashlib.sha256(scope.encode()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            state = self._write_store(
                tmp,
                request_id,
                {"scope_hash": sh, "delivery_state": "native_governed_plan_missing", "state": "failed"},
            )
            out = workspace_discussion_receipt(request_id, scope, state_dir=state)
        self.assertEqual(out["status"], "discussion_requires_review")
        self.assertEqual(out["request_id"], request_id)
        self.assertTrue(out.get("question_retained"))
        self.assertEqual(out.get("delivery_state"), "native_governed_plan_missing")

    def test_stale_plan_missing_marker_with_non_failed_state_stays_unresolved(self) -> None:
        request_id = "req-stale-marker"
        scope = "biggy:s1"
        sh = hashlib.sha256(scope.encode()).hexdigest()
        marker = {"scope_hash": sh, "delivery_state": "native_governed_plan_missing"}
        for lifecycle in ("accepted", "in_progress", "submitting", "unknown"):
            with tempfile.TemporaryDirectory() as tmp:
                state = self._write_store(tmp, request_id, {**marker, "state": lifecycle})
                out = workspace_discussion_receipt(request_id, scope, state_dir=state)
            self.assertEqual(out["status"], "unresolved", msg=lifecycle)

    def test_unrelated_delivery_stays_unresolved(self) -> None:
        request_id = "req-open"
        scope = "biggy:s1"
        sh = hashlib.sha256(scope.encode()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            state = self._write_store(tmp, request_id, {"scope_hash": sh, "delivery_state": "in_progress"})
            out = workspace_discussion_receipt(request_id, scope, state_dir=state)
        self.assertEqual(out["status"], "unresolved")

    def test_wrong_scope_stays_unresolved_even_when_failed_marker(self) -> None:
        request_id = "req-a"
        with tempfile.TemporaryDirectory() as tmp:
            state = self._write_store(
                tmp,
                request_id,
                {
                    "scope_hash": hashlib.sha256(b"biggy:other").hexdigest(),
                    "delivery_state": "native_governed_plan_missing",
                    "state": "failed",
                },
            )
            out = workspace_discussion_receipt(request_id, "biggy:expected", state_dir=state)
        self.assertEqual(out["status"], "unresolved")


class FastVoiceGptIntegrationTests(unittest.TestCase):
    @patch.dict("os.environ", {"BIGGY_GPT_PRIMARY": "1"}, clear=False)
    @patch("api.biggy_gpt.request_gpt_reply")
    def test_provider_unavailable_handoff_not_local(self, mock_gpt) -> None:
        mock_gpt.return_value = _provider_unavailable("req-prov-001", "gpt_readiness_timeout")
        out = request_fast_voice_reply(
            "general question",
            personality="biggy",
            conversation_request_id="req-prov-001",
            conversation_scope="biggy:sess-001",
        )
        self.assertTrue(out.get("agent_handoff"))
        self.assertNotEqual(out.get("backend"), "local")

    @patch.dict("os.environ", {}, clear=True)
    @patch("api.biggy_gpt.request_gpt_reply")
    def test_gpt_disabled_is_configuration_error_not_v6(self, mock_gpt) -> None:
        self.assertFalse(enabled())
        out = request_fast_voice_reply("hi", personality="biggy", conversation_scope="biggy:sess-001")
        mock_gpt.assert_not_called()
        self.assertEqual(out.get("delivery_state"), "gpt_primary_disabled")
        self.assertNotEqual(out.get("backend"), "local")


class RequestGptReplyClassificationTests(unittest.TestCase):
    @patch.dict("os.environ", {"BIGGY_GPT_PRIMARY": "1"}, clear=False)
    def test_missing_rpc_binary_is_routing_error(self) -> None:
        def factory():
            raise FileNotFoundError("codex")

        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            with patch("api.biggy_gpt.fcntl.flock"), patch("api.biggy_gpt.os.open", return_value=1), patch(
                "api.biggy_gpt.os.close"
            ), patch(
                "pathlib.Path.read_text",
                return_value='{"receiver":"01a11b49-4ade-7f23-b804-13d42b2a33a5","requests":{}}',
            ), patch("api.biggy_gpt._save"):
                result = request_gpt_reply(
                    [{"role": "user", "content": "x"}],
                    request_id="req-bin",
                    state_dir=state_dir / "biggy-gpt",
                    rpc_factory=factory,
                    conversation_scope="biggy:t",
                )
        self.assertEqual(result.get("delivery_state"), "gpt_rpc_binary_missing")


if __name__ == "__main__":
    unittest.main()
