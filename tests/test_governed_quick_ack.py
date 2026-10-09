"""Governed dialog routine: Biggy quick ack after native accept, before ARGUS final."""

from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from api.biggy_gpt import request_gpt_reply
from api.governed_quick_ack import (
    GOVERNED_QUICK_ACK_SPOKEN,
    LANE_BROWSER,
    LANE_SMEDLEY,
    governed_ack_http_fields,
    governed_ack_metadata_for_request,
    queue_governed_native_accept_ack,
    resolve_governed_ack_delivery_lane,
    resolve_governed_ack_delivery_lane_from_chat_body,
)
from api.routes import _return_biggy_fast_voice_route

_GULF_ROUTED = {
    "delivery_state": "completed",
    "reply": "**A.R.G.U.S.:** Gulf storm active.",
    "spoken_text": "Gulf storm active.",
    "backend": "governed_pa",
    "transport": "gulf_storm_direct_nhc",
    "correlation_id": "corr-ack-1",
    "delivery_presentation": "gulf_storm_tracking_map",
    "argus_response": True,
    "timing": {"request_id": "req-ack-1", "lane": "governed_pa_direct"},
    "tts_ack_queued": True,
    "ack_spoken_text": GOVERNED_QUICK_ACK_SPOKEN,
    "_ack_spoken_text": GOVERNED_QUICK_ACK_SPOKEN,
    "biggy_quick_ack_request_id": "req-ack-1",
}


@contextmanager
def _route_lock():
    yield


class GovernedQuickAckTests(unittest.TestCase):
    def test_delivery_lane_resolution(self) -> None:
        self.assertEqual(LANE_BROWSER, resolve_governed_ack_delivery_lane(pedal_owned=False, server_speak=False))
        self.assertEqual(LANE_SMEDLEY, resolve_governed_ack_delivery_lane(pedal_owned=True, server_speak=False))
        self.assertEqual(
            LANE_SMEDLEY,
            resolve_governed_ack_delivery_lane_from_chat_body({"ptt_owned_tts": True}),
        )
        self.assertEqual(
            LANE_BROWSER,
            resolve_governed_ack_delivery_lane_from_chat_body(
                {"display_message": "Hey Biggy, Gulf map"}
            ),
        )
        self.assertEqual(
            LANE_SMEDLEY,
            resolve_governed_ack_delivery_lane_from_chat_body(
                {"ptt_owned_tts": True, "display_message": "Hey Biggy, Gulf map"}
            ),
        )

    def test_queue_once_per_request_id_journal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conversation.json"
            store = {"requests": {}}
            with patch("api.argus_route.queue_biggy_austin_ack") as mock_ack:
                mock_ack.return_value = {"queued": True}
                first = queue_governed_native_accept_ack(
                    "req-once-1",
                    delivery_lane=LANE_SMEDLEY,
                    store=store,
                    path=path,
                )
                second = queue_governed_native_accept_ack(
                    "req-once-1",
                    delivery_lane=LANE_SMEDLEY,
                    store=store,
                    path=path,
                )
            self.assertTrue(first.get("queued"))
            self.assertTrue(second.get("duplicate_prevented"))
            self.assertFalse(second.get("queued"))
            mock_ack.assert_called_once()

    def test_browser_lane_skips_smedley_ack(self) -> None:
        with patch("api.argus_route.queue_biggy_austin_ack") as mock_ack, patch(
            "api.biggy_sync_progress.set_governed_quick_ack"
        ) as mock_sync:
            out = queue_governed_native_accept_ack(
                "req-browser-1",
                conversation_scope="biggy:sid-1",
                delivery_lane=LANE_BROWSER,
            )
        mock_ack.assert_not_called()
        mock_sync.assert_called_once()
        self.assertTrue(out.get("client_playback"))

    def test_smedley_lane_publishes_sync_progress_for_gui_receipt(self) -> None:
        with patch("api.argus_route.queue_biggy_austin_ack", return_value={"queued": True}), patch(
            "api.biggy_sync_progress.set_governed_quick_ack"
        ) as mock_sync, patch("api.biggy_sync_progress.start"):
            out = queue_governed_native_accept_ack(
                "req-smedley-sync-1",
                conversation_scope="biggy:1413dff0aabc",
                delivery_lane=LANE_SMEDLEY,
            )
        mock_sync.assert_called_once()
        self.assertFalse(out.get("client_playback"))
        self.assertEqual(mock_sync.call_args.args[1].get("delivery_lane"), LANE_SMEDLEY)

    def test_ack_failure_does_not_raise(self) -> None:
        with patch("api.argus_route.queue_biggy_austin_ack", side_effect=RuntimeError("sidecar")):
            out = queue_governed_native_accept_ack("req-fail-ack", delivery_lane=LANE_SMEDLEY)
        self.assertFalse(out.get("queued"))
        self.assertEqual(out.get("state"), "dispatch_failed")

    def test_metadata_reads_journal_without_store(self) -> None:
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = "biggy:s-read"
            sh = hashlib.sha256(scope.encode()).hexdigest()
            (root / "conversation.json").write_text(
                json.dumps(
                    {
                        "requests": {
                            "req-meta-1": {
                                "scope_hash": sh,
                                "governed_quick_ack": {
                                    "state": "queued_browser",
                                    "queued": True,
                                    "delivery_lane": LANE_BROWSER,
                                },
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            meta = governed_ack_metadata_for_request(
                "req-meta-1",
                conversation_scope=scope,
                state_dir=root,
            )
        self.assertTrue(meta.get("tts_ack_client_intent"))
        self.assertFalse(meta.get("tts_ack_played"))

    def test_http_fields_from_journal(self) -> None:
        store = {
            "requests": {
                "req-http-1": {
                    "governed_quick_ack": {
                        "state": "queued_browser",
                        "delivery_lane": LANE_BROWSER,
                        "queued": True,
                    }
                }
            }
        }
        fields = governed_ack_http_fields("req-http-1", store=store)
        self.assertTrue(fields.get("tts_ack_queued"))
        self.assertEqual(fields.get("ack_spoken_text"), GOVERNED_QUICK_ACK_SPOKEN)

    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_fast_route_passes_ack_gate_to_argus_queue(self, mock_argus) -> None:
        mock_argus.return_value = {"queued": True}
        session = SimpleNamespace(
            session_id="s1",
            messages=[],
            _home_generation=1,
            title="",
            pending_user_message=None,
            active_stream_id=None,
            pending_started_at=None,
            save=MagicMock(),
            compact=lambda: {"session_id": "s1"},
        )
        body: dict = {}

        def _respond(_h, payload, status=200):
            body.update(payload)
            return payload

        with patch("api.routes.LOCK", _route_lock()):
            _return_biggy_fast_voice_route(
                SimpleNamespace(),
                session,
                "track gulf storm",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=_respond,
                pedal_owned=True,
                home_generation=1,
            )
        mock_argus.assert_called_once()
        self.assertEqual(mock_argus.call_args.kwargs.get("wait_ack_correlation_id"), "req-ack-1")
        self.assertTrue(body.get("tts_server_queued"))
        self.assertNotEqual(session.messages[-1].get("content"), GOVERNED_QUICK_ACK_SPOKEN)

    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_pedal_argus_queue_failure_sets_hard_bind(self, mock_argus) -> None:
        mock_argus.return_value = {"queued": False, "reason": "speak_failed"}
        session = SimpleNamespace(
            session_id="s1",
            messages=[],
            _home_generation=1,
            title="",
            pending_user_message=None,
            active_stream_id=None,
            pending_started_at=None,
            save=MagicMock(),
            compact=lambda: {"session_id": "s1"},
        )
        with patch("api.routes.LOCK", _route_lock()):
            _return_biggy_fast_voice_route(
                SimpleNamespace(),
                session,
                "track gulf storm",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=lambda _h, p, status=200: p,
                pedal_owned=True,
                home_generation=1,
            )
        last = session.messages[-1]
        self.assertTrue(last.get("ask_jarvis_hard_bind"))
        self.assertTrue(last.get("argus_speech_failed"))

    def test_native_accept_triggers_quick_ack(self) -> None:
        from tests.test_biggy_gpt_thread_lifecycle import _FakeRpc, _scope_hash, _write_store
        from api.biggy_gpt import QUALIFIED_RECEIVER

        tmp = tempfile.TemporaryDirectory()
        state_dir = __import__("pathlib").Path(tmp.name)
        scope = "biggy:sess-ack-native"
        sh = _scope_hash(scope)
        _write_store(
            state_dir,
            scope,
            {
                "receiver": QUALIFIED_RECEIVER,
                "requests": {},
                "scopes": {sh: {"state": "ready", "receiver": "thread-ack-1"}},
            },
        )
        rpc = _FakeRpc(resume_ok={"thread-ack-1"})
        with patch("api.biggy_gpt.enabled", return_value=True), patch(
            "api.biggy_gpt_rpc.Rpc", return_value=rpc
        ), patch("api.governed_quick_ack.queue_governed_native_accept_ack") as mock_q:
            request_gpt_reply(
                [{"role": "user", "content": "track the gulf storm map"}],
                request_id="req-native-ack",
                state_dir=state_dir,
                conversation_scope=scope,
                expect_governed_plan=True,
                ack_delivery_lane=LANE_BROWSER,
                deadline_seconds=0.02,
            )
        mock_q.assert_called_once()
        self.assertEqual(mock_q.call_args.kwargs.get("delivery_lane"), LANE_BROWSER)

    def test_typed_browser_does_not_force_server_argus_queue(self) -> None:
        session = SimpleNamespace(
            session_id="s1",
            messages=[],
            _home_generation=1,
            title="",
            pending_user_message=None,
            active_stream_id=None,
            pending_started_at=None,
            save=MagicMock(),
            compact=lambda: {"session_id": "s1"},
        )
        body: dict = {}

        with patch("api.routes.LOCK", _route_lock()), patch(
            "api.argus_route.queue_argus_smedley_tts"
        ) as mock_argus:
            _return_biggy_fast_voice_route(
                SimpleNamespace(),
                session,
                "track gulf storm",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=lambda _h, p, status=200: body.update(p) or p,
                pedal_owned=False,
                home_generation=1,
            )
        mock_argus.assert_not_called()
        self.assertFalse(body.get("tts_server_queued"))


if __name__ == "__main__":
    unittest.main()
