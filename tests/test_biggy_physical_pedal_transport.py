"""Physical Biggy PTT: transport selects native GPT sync path, not utterance keywords."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from api.governed_quick_ack import chat_body_physical_pedal_transport
from api.native_gpt_entry import composer_requires_biggy_gpt_gate
from api import routes
from tests.test_ptt_governed_quick_ack import pedal_source_path

_PEDAL = pedal_source_path()
_MAP_PHRASES = (
    "Hey Biggy, have Argus pull me a tracking map for Hurricane Isaiah in the Gulf of Mexico.",
    "Could you show me storm tracks near Galveston this week?",
    "What's on my calendar tomorrow?",
)


class BiggyPhysicalPedalTransportTests(unittest.TestCase):
    def test_transport_marker_without_keywords(self) -> None:
        body = {
            "voice_transport": "jarvis_physical_pedal",
            "ptt_owned_tts": True,
            "message": "wrapped",
            "display_message": _MAP_PHRASES[0],
        }
        self.assertTrue(chat_body_physical_pedal_transport(body))

    def test_native_gpt_gate_for_physical_pedal_ordinary_wording(self) -> None:
        session = SimpleNamespace(profile="biggy", session_id="13bebbcf7cfe")
        body = {"voice_transport": "jarvis_physical_pedal", "ptt_owned_tts": True}
        for phrase in _MAP_PHRASES:
            with self.subTest(phrase=phrase[:48]):
                self.assertTrue(
                    composer_requires_biggy_gpt_gate(session, phrase, body=body),
                    "physical pedal must always enter native GPT gate",
                )

    def test_sync_chat_skips_keyword_hard_bind_for_physical_pedal(self) -> None:
        session = SimpleNamespace(
            session_id="13bebbcf7cfe",
            profile="biggy",
            messages=[],
            _home_generation=0,
            title="",
            pending_user_message=None,
            active_stream_id=None,
            pending_started_at=None,
            save=MagicMock(),
            compact=lambda: {"session_id": "13bebbcf7cfe"},
        )
        handler = SimpleNamespace()
        body = {
            "session_id": "13bebbcf7cfe",
            "message": "wrapper",
            "display_message": _MAP_PHRASES[0],
            "voice_transport": "jarvis_physical_pedal",
            "ptt_owned_tts": True,
        }
        captured: dict = {}

        def _sync_turn(*_a, **_k):
            captured["sync"] = True
            return {
                "status": "governed_completed",
                "routed": {
                    "ok": True,
                    "reply": "map",
                    "spoken_text": "map",
                    "backend": "governed_pa",
                    "delivery_state": "completed",
                    "delivery_presentation": "gulf_storm_tracking_map",
                    "timing": {"request_id": "req-physical-1"},
                    "governed_handoff_request_id": "req-physical-1",
                },
            }

        with patch.object(routes, "get_session", return_value=session), patch.object(
            routes, "j", side_effect=lambda _h, payload, status=200: payload
        ), patch(
            "api.native_gpt_entry.execute_sync_composer_gpt_primary_turn",
            _sync_turn,
        ), patch(
            "api.routes._handle_argus_sync_hard_bind",
            side_effect=AssertionError("keyword hard-bind must not run for physical pedal"),
        ) as hard_bind, patch(
            "api.routes._return_biggy_fast_voice_route",
            side_effect=lambda *_a, **_k: {"status": "done", "pedal": True},
        ):
            routes._handle_chat_sync(handler, body)

        hard_bind.assert_not_called()
        self.assertTrue(captured.get("sync"))

    def test_live_pedal_post_chat_uses_sync_api_only(self) -> None:
        self.assertTrue(_PEDAL.is_file())
        source = _PEDAL.read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_post_chat")
        segment = ast.get_source_segment(source, fn) or ""
        self.assertIn('endpoint = "/api/chat"', segment)
        self.assertNotIn("_is_ask_jarvis_prompt(display_message", segment)
        self.assertIn('payload["ptt_owned_tts"] = True', segment)
        self.assertIn('payload["voice_transport"] = "jarvis_physical_pedal"', segment)

    def test_pedal_fail_closed_helper_present(self) -> None:
        source = _PEDAL.read_text(encoding="utf-8")
        self.assertIn("def _biggy_server_owns_final_voice", source)
        self.assertIn("_biggy_server_owns_final_voice(data)", source)

    def test_physical_pedal_sync_scoped_to_biggy_profile_only(self) -> None:
        body = {"voice_transport": "jarvis_physical_pedal", "ptt_owned_tts": True}
        biggy = SimpleNamespace(profile="biggy")
        smedley = SimpleNamespace(profile="smedley")
        self.assertTrue(routes._physical_biggy_pedal_sync(body, biggy))
        self.assertFalse(routes._physical_biggy_pedal_sync(body, smedley))

    def test_smedley_pedal_transport_does_not_force_native_gpt_gate(self) -> None:
        session = SimpleNamespace(profile="smedley", session_id="smed-doc")
        body = {"voice_transport": "jarvis_physical_pedal", "ptt_owned_tts": True}
        self.assertFalse(
            composer_requires_biggy_gpt_gate(session, _MAP_PHRASES[0], body=body),
        )

    def test_smedley_sync_pedal_flags_keep_document_lane(self) -> None:
        session = SimpleNamespace(
            session_id="smed-doc-lane",
            profile="smedley",
            messages=[],
            _home_generation=0,
            title="",
            pending_user_message=None,
            active_stream_id=None,
            pending_started_at=None,
            save=MagicMock(),
            compact=lambda: {"session_id": "smed-doc-lane"},
        )
        handler = MagicMock()
        body = {
            "session_id": "smed-doc-lane",
            "message": "wrapper",
            "display_message": "Ask Jarvis for the wiring schematic on this motor.",
            "voice_transport": "jarvis_physical_pedal",
            "ptt_owned_tts": True,
        }
        doc_reply = {
            "handled": True,
            "reply": "schematic text",
            "spoken_reply": "schematic spoken",
            "active_document": {"source": "test"},
        }

        with patch.object(routes, "get_session", return_value=session), patch.object(
            routes, "_try_named_document", return_value=None
        ), patch.object(routes, "_try_pa_conversation", return_value=None), patch.object(
            routes, "j", side_effect=lambda _h, payload, status=200: payload
        ), patch(
            "api.argus_route.is_argus_command", return_value=True
        ), patch(
            "api.smedley_document_route.is_document_request", return_value=True
        ), patch(
            "api.smedley_document_route.try_document_route", return_value=doc_reply
        ), patch(
            "api.native_gpt_entry.execute_sync_composer_gpt_primary_turn",
            side_effect=AssertionError("native GPT must not run for Smedley document pedal"),
        ), patch(
            "api.argus_route.queue_argus_smedley_tts", return_value={"queued": False}
        ), patch(
            "api.argus_route.wait_final_playback_complete", return_value={"ok": True}
        ):
            out = routes._handle_chat_sync(handler, body)

        self.assertIsInstance(out, dict)
        self.assertNotEqual(
            out.get("error"),
            "physical_pedal_requires_native_gpt_completion",
        )

    def test_physical_biggy_sync_ignores_prompt_voice_personality(self) -> None:
        session = SimpleNamespace(
            session_id="13bebbcf7cfe",
            profile="biggy",
            messages=[],
            _home_generation=0,
            title="",
            pending_user_message=None,
            active_stream_id=None,
            pending_started_at=None,
            save=MagicMock(),
            compact=lambda: {"session_id": "13bebbcf7cfe"},
        )
        handler = SimpleNamespace()
        body = {
            "session_id": "13bebbcf7cfe",
            "message": "wrapper",
            "display_message": _MAP_PHRASES[0],
            "voice_transport": "jarvis_physical_pedal",
            "ptt_owned_tts": True,
        }
        seen_personality: list[str] = []

        def _sync_turn(_s, _msg, _body, **kwargs):
            seen_personality.append(str(kwargs.get("voice_personality")))
            return {
                "status": "governed_completed",
                "routed": {
                    "ok": True,
                    "reply": "map",
                    "spoken_text": "map",
                    "backend": "governed_pa",
                    "delivery_state": "completed",
                    "response_actor": "argus",
                    "timing": {"request_id": "req-physical-2"},
                    "governed_handoff_request_id": "req-physical-2",
                },
            }

        with patch.object(routes, "get_session", return_value=session), patch.object(
            routes, "j", side_effect=lambda _h, payload, status=200: payload
        ), patch(
            "api.native_gpt_entry.execute_sync_composer_gpt_primary_turn",
            _sync_turn,
        ), patch(
            "api.biggy_voice_route.resolve_fast_voice_personality",
            side_effect=AssertionError("prompt regex personality must not run"),
        ), patch(
            "api.routes._return_biggy_fast_voice_route",
            side_effect=lambda *_a, **_k: {"status": "done", "pedal": True},
        ):
            for phrase in _MAP_PHRASES:
                body["display_message"] = phrase
                routes._handle_chat_sync(handler, body)

        self.assertTrue(seen_personality)
        for value in seen_personality:
            self.assertEqual(value, routes._fast_voice_default_personality(session))

    def test_biggy_server_owns_final_voice_on_response_actor_only(self) -> None:
        owns = _pedal_function("_biggy_server_owns_final_voice")
        data = {
            "response_actor": "argus",
            "answer": "storm map ready",
            "spoken_text": "storm map ready",
        }
        self.assertTrue(owns(data))
        ordinary = {"response_actor": "biggy", "answer": "ok", "spoken_text": "ok"}
        self.assertFalse(owns(ordinary))

    def test_biggy_ask_webui_skips_local_retrieve_and_posts_raw_prompt(self) -> None:
        response = MagicMock()
        response.status_code = 200
        response.headers = {"Content-Type": "application/json"}
        response.json.return_value = {"answer": "ok", "spoken_text": "ok"}
        post_chat = MagicMock(return_value=response)

        def _retrieve(_text):
            raise AssertionError("local retrieve must not run")

        ask_webui = _pedal_ask_webui_binding(
            retrieve=_retrieve,
            _post_chat=post_chat,
        )
        ask_webui(_MAP_PHRASES[1], instance="biggy")

        post_chat.assert_called()
        kwargs = post_chat.call_args.kwargs
        self.assertEqual(kwargs.get("display_message"), _MAP_PHRASES[1])


def _pedal_function(name: str):
    source = _PEDAL.read_text(encoding="utf-8")
    tree = ast.parse(source)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    namespace: dict = {}
    exec(compile(ast.Module([node], type_ignores=[]), str(_PEDAL), "exec"), namespace)
    return namespace[name]


def _pedal_ask_webui_binding(**overrides):
    source = _PEDAL.read_text(encoding="utf-8")
    tree = ast.parse(source)
    wanted = ("_is_named_rag_prompt", "_biggy_server_owns_final_voice", "ask_webui")
    nodes = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name in wanted
    ]
    namespace = {
        "re": re,
        "requests": MagicMock(),
        "resolve_session_for_turn": MagicMock(),
        "ptt_reasoning_effort": lambda **_: "low",
        "apply_operator_instructions": lambda msg: msg,
        "apply_ptt_direct_response_instruction": lambda msg, **_: msg,
        "build_grounded_message": lambda text, _ctx: text,
        "is_storytelling_request": lambda _text: False,
        "post_ptt_heartbeat": MagicMock(),
        "retrieve": MagicMock(),
        "_post_chat": MagicMock(),
        "_consume_story_stream": MagicMock(),
        "_sync_compat_mirrors": MagicMock(),
        "session_ids": {},
    }
    namespace.update(overrides)
    exec(compile(ast.Module(nodes, type_ignores=[]), str(_PEDAL), "exec"), namespace)
    return namespace["ask_webui"]


if __name__ == "__main__":
    unittest.main()
