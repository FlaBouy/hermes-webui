"""PTT governed quick ack — explicit transport flag and pedal HTTP contracts."""

from __future__ import annotations

import ast
import importlib.util
import unittest
from pathlib import Path
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from api.governed_quick_ack import (
    LANE_BROWSER,
    LANE_SMEDLEY,
    chat_body_pedal_owned_tts,
    resolve_governed_ack_delivery_lane_from_chat_body,
)
from api.native_gpt_entry import complete_sync_governed_handoff
from api.routes import _chat_body_ptt_owned_tts, _return_biggy_fast_voice_route

REPO = Path(__file__).resolve().parents[1]
_LIVE_PEDAL = Path("/Users/rick/jarvis-pedal/jarvis-webui-voice-pedal.py")
_TRACKED_PEDAL = REPO / "docs/repair/runtime/jarvis-webui-voice-pedal.py"


def pedal_source_path() -> Path:
    """Prefer live Smedley pedal; CI/portable runs use tracked repair snapshot."""
    return _LIVE_PEDAL if _LIVE_PEDAL.is_file() else _TRACKED_PEDAL


_PEDAL_PY = pedal_source_path()
_GULF_ROUTED = {
    "delivery_state": "completed",
    "reply": "**A.R.G.U.S.:** Gulf storm active.",
    "spoken_text": "Gulf storm active.",
    "backend": "governed_pa",
    "correlation_id": "corr-ptt-1",
    "delivery_presentation": "gulf_storm_tracking_map",
    "argus_response": True,
    "governed_handoff_request_id": "26420b87-d36c-487e-8112-8417e3e82091",
    "timing": {"request_id": "26420b87-d36c-487e-8112-8417e3e82091", "lane": "governed_pa_direct"},
}


def _session() -> SimpleNamespace:
    return SimpleNamespace(
        session_id="13bebbcf7cfe",
        messages=[],
        _home_generation=1,
        title="",
        pending_user_message=None,
        active_stream_id=None,
        pending_started_at=None,
        save=MagicMock(),
        compact=lambda: {"session_id": "13bebbcf7cfe"},
    )


@contextmanager
def _route_lock():
    yield


class PttGovernedQuickAckTests(unittest.TestCase):
    def test_display_message_without_ptt_flag_is_not_pedal_owned(self) -> None:
        body = {"session_id": "13bebbcf7cfe", "message": "wrapped", "display_message": "Hey Biggy, map"}
        self.assertFalse(chat_body_pedal_owned_tts(body))
        self.assertFalse(_chat_body_ptt_owned_tts(body))
        self.assertEqual(LANE_BROWSER, resolve_governed_ack_delivery_lane_from_chat_body(body))

    def test_explicit_ptt_owned_tts_enables_pedal_lane(self) -> None:
        body = {"ptt_owned_tts": True, "display_message": "Gulf map"}
        self.assertTrue(chat_body_pedal_owned_tts(body))
        self.assertEqual(LANE_SMEDLEY, resolve_governed_ack_delivery_lane_from_chat_body(body))

    def test_browser_local_voice_not_pedal_owned(self) -> None:
        body = {
            "display_message": "Hey Biggy",
            "biggy_local_voice": True,
            "ptt_owned_tts": False,
        }
        self.assertFalse(chat_body_pedal_owned_tts(body))
        self.assertEqual(LANE_SMEDLEY, resolve_governed_ack_delivery_lane_from_chat_body(body))

    def test_complete_sync_handoff_binds_journal_request_id(self) -> None:
        session = SimpleNamespace(session_id="13bebbcf7cfe", profile="biggy", messages=[])

        def _finalize(_session, _msg, *, active_request_id=None):
            return {
                "ok": True,
                "request_id": "26420b87-d36c-487e-8112-8417e3e82091",
                "envelope": {"bound_request_id": "26420b87-d36c-487e-8112-8417e3e82091"},
            }

        with patch(
            "api.biggy_gpt_governed_bridge.finalize_handoff_for_governed_run",
            _finalize,
        ), patch(
            "api.governed_direct_read.try_direct_governed_read",
            return_value={
                "ok": True,
                "reply": "map",
                "spoken_text": "map",
                "delivery_presentation": "gulf_storm_tracking_map",
            },
        ), patch(
            "api.governed_quick_ack.governed_ack_http_fields",
            return_value={"tts_ack_queued": True},
        ):
            out = complete_sync_governed_handoff(session, "gulf map", request_id=None)

        self.assertEqual(
            out.get("governed_handoff_request_id"),
            "26420b87-d36c-487e-8112-8417e3e82091",
        )
        self.assertEqual(
            (out.get("timing") or {}).get("request_id"),
            "26420b87-d36c-487e-8112-8417e3e82091",
        )

    @patch("api.argus_route.queue_argus_smedley_tts", return_value={"queued": True})
    def test_pedal_owned_queues_argus_server_tts(self, _mock_queue) -> None:
        handler = SimpleNamespace()
        session = _session()
        captured: dict = {}

        def _respond(_h, payload, status=200):
            captured.update(payload)
            return payload

        with patch("api.routes.LOCK", _route_lock()):
            _return_biggy_fast_voice_route(
                handler,
                session,
                "gulf map",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=_respond,
                pedal_owned=True,
                home_generation=1,
            )
        self.assertTrue(captured.get("tts_server_queued"))
        self.assertTrue(captured.get("ask_jarvis_hard_bind"))

    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_argus_queue_failure_hard_bind_suppresses_pedal_austin(self, mock_queue) -> None:
        mock_queue.side_effect = RuntimeError("sidecar down")
        handler = SimpleNamespace()
        session = _session()
        captured: dict = {}

        def _respond(_h, payload, status=200):
            captured.update(payload)
            return payload

        with patch("api.routes.LOCK", _route_lock()):
            _return_biggy_fast_voice_route(
                handler,
                session,
                "gulf map",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=_respond,
                pedal_owned=True,
                home_generation=1,
            )
        self.assertFalse(captured.get("tts_server_queued"))
        self.assertTrue(captured.get("tts_final_queue_failed"))
        self.assertTrue(captured.get("argus_speech_failed"))
        self.assertTrue(captured.get("ask_jarvis_hard_bind"))
        self.assertNotEqual(captured.get("tts_owner"), "biggy_pedal_austin")

    def test_live_pedal_post_chat_sets_ptt_owned_on_both_endpoints(self) -> None:
        self.assertTrue(_PEDAL_PY.is_file(), "live jarvis-pedal source required")
        source = _PEDAL_PY.read_text(encoding="utf-8")
        tree = ast.parse(source)
        post_chat = next(
            (node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_post_chat"),
            None,
        )
        self.assertIsNotNone(post_chat)
        assigns = {
            (t.targets[0].id if isinstance(t.targets[0], ast.Name) else None): t
            for t in post_chat.body
            if isinstance(t, ast.Assign) and t.targets and isinstance(t.targets[0], ast.Name)
        }
        ptt_assign = assigns.get("payload")
        self.assertIsNotNone(ptt_assign)
        # Must set ptt_owned_tts for every pedal POST, not only smedley instance.
        fn_src = ast.get_source_segment(source, post_chat) or source
        self.assertIn('"ptt_owned_tts"', fn_src)
        self.assertIn("True", fn_src)
        self.assertNotIn("_is_ask_jarvis_prompt(display_message", fn_src)
        self.assertIn('endpoint = "/api/chat"', fn_src)


if __name__ == "__main__":
    unittest.main()
