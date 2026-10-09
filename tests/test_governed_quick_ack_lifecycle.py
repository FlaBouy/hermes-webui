"""Lifecycle close: browser ack binding, sync-progress finish, production JS extraction."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from api import biggy_sync_progress
from api.routes import _return_biggy_fast_voice_route
from tests.js_source_extract import extract_function

REPO = Path(__file__).resolve().parents[1]
BRAND_JS = REPO / "static" / "biggy-brand.js"
MESSAGES_JS = REPO / "static" / "messages.js"
NODE = shutil.which("node")

_GULF_ROUTED = {
    "delivery_state": "completed",
    "reply": "**A.R.G.U.S.:** Gulf storm active.",
    "spoken_text": "Gulf storm active.",
    "backend": "governed_pa",
    "transport": "gulf_storm_direct_nhc",
    "correlation_id": "corr-life-1",
    "delivery_presentation": "gulf_storm_tracking_map",
    "argus_response": True,
    "timing": {"request_id": "req-life-1", "lane": "governed_pa_direct"},
}


def _brand_governed_ack_helpers_src() -> str:
    src = BRAND_JS.read_text(encoding="utf-8")
    names = [
        "governedQuickAckDispositionStore",
        "governedQuickAckDisposition",
        "markGovernedQuickAckDisposition",
        "routeOutputMuted",
        "governedQuickAckMatchesBoundTurn",
        "bindGovernedQuickAckPoll",
        "clearGovernedQuickAckPoll",
        "maybePlayGovernedQuickAckFromSync",
    ]
    prelude = "let biggySyncProgressBound = { sid: '', requestId: '' };\n"
    prelude += "const GOVERNED_QUICK_ACK_STORE_KEY = 'hermes-governed-quick-ack-v1';\n"
    prelude += "let spoke = 0;\nfunction speakOnSmedley() { spoke += 1; }\n"
    return prelude + "\n".join(extract_function(src, name) for name in names)


def _messages_chat_start_poll_helpers_src() -> str:
    src = MESSAGES_JS.read_text(encoding="utf-8")
    return "\n".join(
        extract_function(src, name)
        for name in ("_armChatStartGovernedSyncPoll", "_releaseChatStartGovernedSyncPoll")
    )


@unittest.skipIf(NODE is None, "node not on PATH")
class GovernedQuickAckProductionJsTests(unittest.TestCase):
    def test_binding_guard_production_functions(self) -> None:
        script = f"""
globalThis.window = globalThis;
globalThis.document = {{ getElementById: () => null }};
{_brand_governed_ack_helpers_src()}
const store = {{}};
globalThis.sessionStorage = {{
  getItem: (k) => store[k] || null,
  setItem: (k, v) => {{ store[k] = v; }},
}};
const emptyBinding = governedQuickAckMatchesBoundTurn('s1', 'req-stale');
bindGovernedQuickAckPoll('s1', 'req-current');
clearGovernedQuickAckPoll('s1', 'req-current');
bindGovernedQuickAckPoll('s1', 'req-current');
const stale = governedQuickAckMatchesBoundTurn('s1', 'req-stale');
const current = governedQuickAckMatchesBoundTurn('s1', 'req-current');
maybePlayGovernedQuickAckFromSync({{
  governed_quick_ack: {{
    client_playback: true,
    queued: true,
    request_id: 'req-current',
    spoken_text: 'On it.',
  }},
}}, 's1', 'req-current');
maybePlayGovernedQuickAckFromSync({{
  governed_quick_ack: {{
    client_playback: true,
    queued: true,
    request_id: 'req-current',
    spoken_text: 'On it.',
  }},
}}, 's1', 'req-current');
console.log(JSON.stringify({{
  empty_binding: emptyBinding,
  stale,
  current,
  duplicate_blocked: spoke === 1,
}}));
"""
        out = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr or out.stdout)
        data = json.loads(out.stdout)
        self.assertFalse(data["empty_binding"])
        self.assertFalse(data["stale"])
        self.assertTrue(data["current"])
        self.assertTrue(data["duplicate_blocked"])

    def test_chat_start_release_runs_on_api_error(self) -> None:
        script = f"""
globalThis.window = globalThis;
let chatStartSyncPoll = null;
let cleared = 0;
let boundCleared = 0;
const activeSid = 'sid-err';
const chatRequestId = 'req-err';
window.__biggyBindGovernedQuickAckPoll = () => {{}};
window.__biggyPollSyncProgress = () => {{}};
window.__biggyClearGovernedQuickAckPoll = () => {{ boundCleared += 1; }};
{_messages_chat_start_poll_helpers_src()}
chatStartSyncPoll = _armChatStartGovernedSyncPoll(activeSid, chatRequestId);
const originalClear = clearInterval;
globalThis.clearInterval = (h) => {{ if (h === chatStartSyncPoll) cleared += 1; originalClear(h); }};
let err;
try {{
  throw Object.assign(new Error('chat/start failed'), {{ status: 500 }});
}} catch (e) {{
  err = e;
  _releaseChatStartGovernedSyncPoll(chatStartSyncPoll, activeSid, chatRequestId);
}}
console.log(JSON.stringify({{
  cleared: cleared === 1,
  bound_cleared: boundCleared === 1,
  message: err && err.message,
}}));
"""
        out = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr or out.stdout)
        data = json.loads(out.stdout)
        self.assertTrue(data["cleared"])
        self.assertTrue(data["bound_cleared"])
        self.assertEqual(data["message"], "chat/start failed")


class GovernedSyncProgressLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        biggy_sync_progress._RUNS.clear()

    def test_finish_only_matching_browser_ack_request(self) -> None:
        biggy_sync_progress.set_governed_quick_ack(
            "s-pedal",
            {"request_id": "req-a", "state": "queued_browser", "queued": True},
        )
        biggy_sync_progress.tool_started("s-pedal", "c1", "weather_read", {"q": "x"})
        biggy_sync_progress.finish_governed_browser_ack_progress("s-pedal", "req-b")
        self.assertTrue(biggy_sync_progress.snapshot("s-pedal")["active"])
        biggy_sync_progress.finish_governed_browser_ack_progress("s-pedal", "req-a")
        self.assertFalse(biggy_sync_progress.snapshot("s-pedal")["active"])

    def test_fast_route_finishes_browser_sync_progress(self) -> None:
        biggy_sync_progress.set_governed_quick_ack(
            "s-fast",
            {"request_id": "req-life-1", "state": "queued_browser", "queued": True},
        )
        session = SimpleNamespace(
            session_id="s-fast",
            messages=[],
            _home_generation=1,
            title="",
            pending_user_message=None,
            active_stream_id=None,
            pending_started_at=None,
            save=MagicMock(),
            compact=lambda: {"session_id": "s-fast"},
        )

        @contextmanager
        def _route_lock():
            yield

        with patch("api.routes.LOCK", _route_lock()), patch(
            "api.argus_route.queue_argus_smedley_tts"
        ) as mock_argus:
            mock_argus.return_value = {"queued": True}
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
        self.assertFalse(biggy_sync_progress.snapshot("s-fast")["active"])


if __name__ == "__main__":
    unittest.main()
