"""Production PTT hydration/completion semantics via Node VM (biggy-brand.js extraction)."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tests.test_ptt_governed_quick_ack import pedal_source_path

REPO = Path(__file__).resolve().parents[1]
VM = REPO / "tests" / "fixtures" / "run_ptt_hydration_vm.mjs"
PEDAL = pedal_source_path()
NODE = shutil.which("node")


def _run_vm(case: str) -> dict:
    assert NODE, "node required"
    proc = subprocess.run(
        [NODE, str(VM), case],
        text=True,
        capture_output=True,
        check=False,
    )
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
    assert proc.returncode == 0, proc.stderr or proc.stdout
    return json.loads(lines[-1])


class PttGuiHydrationProductionVmTests(unittest.TestCase):
    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_foreign_session_guard_blocks_hydrate(self) -> None:
        out = _run_vm("foreign_session")
        self.assertFalse(out["hydrated"])
        self.assertEqual(out["mapCalls"], 0)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_home_dismissed_skips_map_without_failure(self) -> None:
        out = _run_vm("home_dismissed")
        self.assertTrue(out["hydrated"])
        self.assertEqual(out["mapCalls"], 0)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_completion_hydrates_map_once_via_refresh(self) -> None:
        out = _run_vm("valid_completion_map_once")
        self.assertTrue(out["hydrated"])
        self.assertGreaterEqual(out["mapCalls"], 1)
        self.assertTrue(out["second"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_fetch_404_retries_without_map(self) -> None:
        out = _run_vm("fetch_404_no_map")
        self.assertFalse(out["hydrated"])
        self.assertEqual(out["mapCalls"], 0)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_text_only_handoff_does_not_block_hydration(self) -> None:
        out = _run_vm("text_only_handoff_ok")
        self.assertTrue(out["hydrated"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_handoff_map_failure_blocks_hydration_and_refresh(self) -> None:
        out = _run_vm("handoff_map_failure")
        self.assertFalse(out["hydrated"])
        self.assertFalse(out["refresh_ok"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_processing_then_completion_lifecycle(self) -> None:
        out = _run_vm("processing_then_completion")
        self.assertTrue(out["progress"])
        self.assertTrue(out["done"])
        self.assertEqual(out["mapCalls"], 1)


class AskWebuiProcessingHeartbeatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not PEDAL.is_file():
            raise unittest.SkipTest("live jarvis-pedal source required")
        cls._ask_webui = _pedal_ask_webui_exec()

    def test_processing_heartbeat_after_session_validate_rotate_replace(self) -> None:
        ask = AskWebuiProcessingHeartbeatTests._ask_webui
        events: list[str] = []
        session_ids = {"biggy": "sid-stale"}
        posted_sids: list[str] = []

        def _metadata(_instance, sid):
            events.append(f"meta:{sid}")
            return False, 0

        def _replace(_instance, sid, reason=""):
            events.append(f"replace:{sid}:{reason}")
            session_ids["biggy"] = "sid-fresh"
            return "sid-fresh"

        response = _make_pedal_json_response({"answer": "ok", "spoken_text": ""})

        def _post_chat(instance, *_a, **_k):
            posted_sids.append(session_ids.get(instance))
            return response

        def _heartbeat(phase, **kwargs):
            events.append(f"heartbeat:{phase}:{kwargs.get('session_id')}")

        ask(
            "map gulf",
            instance="biggy",
            _session_metadata=_metadata,
            _replace_stale_session=_replace,
            _rotate_if_context_exhausted=lambda *_a, **_k: session_ids["biggy"],
            _post_chat=_post_chat,
            post_ptt_heartbeat=_heartbeat,
            session_ids=session_ids,
        )
        meta_idx = events.index("meta:sid-stale")
        replace_idx = events.index("replace:sid-stale:")
        heartbeat_idx = next(i for i, e in enumerate(events) if e.startswith("heartbeat:processing:"))
        self.assertLess(meta_idx, heartbeat_idx)
        self.assertLess(replace_idx, heartbeat_idx)
        self.assertEqual(posted_sids[0], "sid-fresh")
        self.assertEqual(events[heartbeat_idx], "heartbeat:processing:sid-fresh")

    def test_404_replacement_re_emits_heartbeat_before_retry_post(self) -> None:
        ask = AskWebuiProcessingHeartbeatTests._ask_webui
        events: list[str] = []
        session_ids = {"biggy": "sid-a"}
        post_calls = 0

        def _post_chat(instance, *_a, **_k):
            nonlocal post_calls
            post_calls += 1
            if post_calls == 1:
                return _make_pedal_json_response({}, status=404)
            return _make_pedal_json_response({"answer": "ok", "spoken_text": ""})

        def _replace(_instance, sid, reason=""):
            events.append(f"replace:{sid}:{reason}")
            session_ids["biggy"] = "sid-b"
            return "sid-b"

        def _heartbeat(phase, **kwargs):
            events.append(f"heartbeat:{phase}:{kwargs.get('session_id')}")

        ask(
            "calendar tomorrow",
            instance="biggy",
            _session_metadata=lambda *_a, **_k: (True, 1),
            _replace_stale_session=_replace,
            _rotate_if_context_exhausted=lambda *_a, **_k: session_ids["biggy"],
            _post_chat=_post_chat,
            post_ptt_heartbeat=_heartbeat,
            session_ids=session_ids,
        )
        self.assertEqual(post_calls, 2)
        heartbeats = [e for e in events if e.startswith("heartbeat:processing:")]
        self.assertEqual(len(heartbeats), 2)
        self.assertEqual(heartbeats[0], "heartbeat:processing:sid-a")
        self.assertEqual(heartbeats[1], "heartbeat:processing:sid-b")


def _make_pedal_json_response(payload: dict, status: int = 200):
    from unittest.mock import MagicMock

    response = MagicMock()
    response.status_code = status
    response.headers = {"Content-Type": "application/json"}
    response.json.return_value = payload
    response.raise_for_status = MagicMock()
    if status >= 400:
        response.raise_for_status.side_effect = Exception(f"HTTP {status}")
    return response


def _pedal_ask_webui_exec():
    import re
    from unittest.mock import MagicMock

    source = PEDAL.read_text(encoding="utf-8")
    tree = ast.parse(source)
    wanted = ("_is_named_rag_prompt", "_biggy_server_owns_final_voice", "ask_webui")
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in wanted]
    namespace: dict = {
        "re": re,
        "requests": MagicMock(),
        "resolve_session_for_turn": MagicMock(),
        "ptt_reasoning_effort": lambda **_: "low",
        "apply_operator_instructions": lambda msg: msg,
        "apply_ptt_direct_response_instruction": lambda msg, **_: msg,
        "build_grounded_message": lambda text, _ctx: text,
        "is_storytelling_request": lambda _text: False,
        "post_ptt_heartbeat": MagicMock(),
        "retrieve": MagicMock(return_value=""),
        "_post_chat": MagicMock(),
        "_consume_story_stream": MagicMock(),
        "_sync_compat_mirrors": MagicMock(),
        "_session_metadata": lambda *_a, **_k: (True, 0),
        "_replace_stale_session": lambda _i, sid, reason="": sid,
        "_rotate_if_context_exhausted": lambda _i, sid, _count: sid,
        "_validate_hermes_session": lambda *_a, **_k: True,
        "session_ids": {},
    }
    exec(compile(ast.Module(nodes, type_ignores=[]), str(PEDAL), "exec"), namespace)

    def _bound(text, *, instance, timing=None, skip_rag=False, **overrides):
        saved = {key: namespace.get(key) for key in overrides}
        namespace.update(overrides)
        try:
            return namespace["ask_webui"](text, instance=instance, timing=timing, skip_rag=skip_rag)
        finally:
            namespace.update(saved)

    return _bound


if __name__ == "__main__":
    unittest.main()
