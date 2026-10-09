"""Governed ARGUS fast-route server TTS — behavior at _return_biggy_fast_voice_route."""

from __future__ import annotations

import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from api.argus_route import argus_voice_id
from api.governed_presentation import (
    fast_route_tts_still_current,
    governed_argus_fast_route_needs_server_tts,
    session_has_argus_server_tts_for_correlation,
    try_queue_governed_argus_server_tts,
)
from api.routes import _return_biggy_fast_voice_route

_GULF_ROUTED = {
    "delivery_state": "completed",
    "reply": "**A.R.G.U.S.:** Gulf storm active.",
    "spoken_text": "Gulf storm active.",
    "backend": "governed_pa",
    "transport": "gulf_storm_direct_nhc",
    "correlation_id": "corr-gulf-behavior-1",
    "delivery_presentation": "gulf_storm_tracking_map",
    "argus_response": True,
    "jarvis_response": True,
    "radar_view_model": {"available": True, "schema": "argus.nowcoast_view_model.v1"},
    "timing": {"request_id": "req-gulf-1", "lane": "governed_pa_direct"},
}


def _session() -> SimpleNamespace:
    return SimpleNamespace(
        session_id="sess-tts-1",
        messages=[],
        _home_generation=1,
        title="",
        pending_user_message=None,
        active_stream_id=None,
        pending_started_at=None,
        save=MagicMock(),
        compact=lambda: {"session_id": "sess-tts-1"},
    )


@contextmanager
def _route_lock():
    yield


class GovernedFastVoiceServerTtsTests(unittest.TestCase):
    def test_typed_browser_pedal_not_owned_skips_server_queue(self) -> None:
        handler = SimpleNamespace()
        session = _session()
        captured: dict = {}

        def _respond(_h, payload, status=200):
            captured["payload"] = payload
            captured["status"] = status
            return payload

        with patch("api.routes.LOCK", _route_lock()), patch(
            "api.argus_route.queue_argus_smedley_tts"
        ) as mock_queue:
            _return_biggy_fast_voice_route(
                handler,
                session,
                "track the gulf storm map",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=_respond,
                pedal_owned=False,
                home_generation=1,
            )
        mock_queue.assert_not_called()
        body = captured["payload"]
        self.assertFalse(body.get("tts_server_queued"))
        self.assertFalse(body.get("ask_jarvis_hard_bind"))
        self.assertTrue(body.get("jarvis_response"))
        self.assertIn("radar_view_model", body)
        self.assertEqual(session.messages[-1].get("tts_owner"), "")

    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_pedal_owned_queues_once_with_argus_voice(self, mock_queue) -> None:
        mock_queue.return_value = {"queued": True}
        handler = SimpleNamespace()
        session = _session()
        body: dict = {}

        def _respond(_h, payload, status=200):
            body.update(payload)
            return payload

        with patch("api.routes.LOCK", _route_lock()):
            _return_biggy_fast_voice_route(
                handler,
                session,
                "track the gulf storm map",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=_respond,
                pedal_owned=True,
                home_generation=1,
            )
        mock_queue.assert_called_once()
        self.assertEqual(mock_queue.call_args.kwargs["voice_id"], argus_voice_id())
        self.assertTrue(body.get("tts_server_queued"))
        self.assertTrue(body.get("ask_jarvis_hard_bind"))
        self.assertNotIn("jarvis_response", body)
        session.save.assert_called()
        self.assertTrue(session.messages[-1].get("_tts_final_server_queued"))

    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_queue_exception_still_returns_map_without_false_queued(self, mock_queue) -> None:
        mock_queue.side_effect = RuntimeError("sidecar down")
        handler = SimpleNamespace()
        session = _session()
        body: dict = {}

        def _respond(_h, payload, status=200):
            body.update(payload)
            return payload

        with patch("api.routes.LOCK", _route_lock()):
            _return_biggy_fast_voice_route(
                handler,
                session,
                "track the gulf storm map",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=_respond,
                pedal_owned=True,
                home_generation=1,
            )
        self.assertFalse(body.get("tts_server_queued"))
        self.assertTrue(body.get("tts_final_queue_failed"))
        self.assertTrue(body.get("argus_speech_failed"))
        self.assertTrue(body.get("ask_jarvis_hard_bind"))
        self.assertIn("radar_view_model", body)

    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_duplicate_correlation_does_not_queue_again(self, mock_queue) -> None:
        mock_queue.return_value = {"queued": True}
        session = _session()
        session.messages = [
            {
                "role": "assistant",
                "content": _GULF_ROUTED["reply"],
                "_correlation_id": "corr-gulf-behavior-1",
                "_tts_final_server_queued": True,
                "argus_server_owned": True,
            }
        ]
        handler = SimpleNamespace()
        body: dict = {}

        def _respond(_h, payload, status=200):
            body.update(payload)
            return payload

        with patch("api.routes.LOCK", _route_lock()):
            _return_biggy_fast_voice_route(
                handler,
                session,
                "track the gulf storm map",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=_respond,
                pedal_owned=True,
                home_generation=1,
            )
        self.assertTrue(body.get("duplicate_receipt"))
        mock_queue.assert_not_called()

    def test_persist_failure_never_queues(self) -> None:
        session = _session()
        session.save.side_effect = OSError("disk full")
        handler = SimpleNamespace()

        with patch("api.routes.LOCK", _route_lock()), patch(
            "api.argus_route.queue_argus_smedley_tts"
        ) as mock_queue:
            out = _return_biggy_fast_voice_route(
                handler,
                session,
                "track the gulf storm map",
                dict(_GULF_ROUTED),
                server_speak=False,
                personality="argus",
                respond=lambda _h, p, status=500: p,
                pedal_owned=True,
                home_generation=1,
            )
        mock_queue.assert_not_called()
        self.assertIn("error", out)

    @patch("api.routes._server_speak_smedley")
    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_argus_server_speak_failure_never_calls_austin_smedley(
        self, mock_queue, mock_smedley
    ) -> None:
        mock_queue.return_value = {"queued": False, "reason": "busy"}
        session = _session()
        handler = SimpleNamespace()
        body: dict = {}

        def _respond(_h, payload, status=200):
            body.update(payload)
            return payload

        with patch("api.routes.LOCK", _route_lock()):
            _return_biggy_fast_voice_route(
                handler,
                session,
                "track the gulf storm map",
                dict(_GULF_ROUTED),
                server_speak=True,
                personality="argus",
                respond=_respond,
                pedal_owned=False,
                home_generation=1,
            )
        mock_smedley.assert_not_called()
        self.assertTrue(body.get("argus_speech_failed"))

    def test_still_current_rejects_stale_assistant_row(self) -> None:
        session = SimpleNamespace(
            _home_generation=1,
            messages=[
                {"role": "user", "content": "q"},
                {"role": "assistant", "content": "old", "_correlation_id": "corr-gulf-behavior-1"},
            ],
        )
        still = fast_route_tts_still_current(
            session,
            home_generation=1,
            correlation_id="corr-gulf-behavior-1",
            request_id="req-gulf-1",
            assistant_content="Gulf storm active.",
        )
        self.assertFalse(still())

    def test_calendar_biggy_not_eligible_for_argus_server_queue(self) -> None:
        routed = {"transport": "jarvis_ii_pa_core", "spoken_text": "One event."}
        self.assertFalse(governed_argus_fast_route_needs_server_tts(routed, personality="biggy"))

    @patch("api.argus_route.timing_path_for")
    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_try_queue_passes_timing_path_for_correlation(self, mock_queue, mock_timing) -> None:
        from pathlib import Path

        corr = "corr-timing-bind-1"
        tpath = Path("/tmp/hermes-test-timing/corr-timing-bind-1.json")
        mock_timing.return_value = tpath
        mock_queue.return_value = {"queued": True}
        queued, _final = try_queue_governed_argus_server_tts(
            dict(_GULF_ROUTED, correlation_id=corr),
            personality="argus",
            home_generation=1,
            session=_session(),
            server_tts_eligible=True,
            correlation_id=corr,
        )
        self.assertTrue(queued)
        mock_timing.assert_called_once_with(corr)
        mock_queue.assert_called_once()
        self.assertEqual(mock_queue.call_args.kwargs.get("timing_path"), tpath)

    @patch("api.argus_route.queue_argus_smedley_tts")
    def test_try_queue_respects_server_tts_eligible_false(self, mock_queue) -> None:
        queued, _final = try_queue_governed_argus_server_tts(
            dict(_GULF_ROUTED),
            personality="argus",
            home_generation=1,
            session=_session(),
            server_tts_eligible=False,
        )
        self.assertFalse(queued)
        mock_queue.assert_not_called()

    def test_session_has_prior_server_marker(self) -> None:
        msgs = [
            {
                "role": "assistant",
                "content": "x",
                "_correlation_id": "c1",
                "argus_server_owned": True,
            }
        ]
        self.assertTrue(session_has_argus_server_tts_for_correlation(msgs, "c1", reply="x"))
        self.assertFalse(session_has_argus_server_tts_for_correlation(msgs, "c2"))


if __name__ == "__main__":
    unittest.main()
