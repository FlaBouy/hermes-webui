"""Governed quick ack: chat/start sync poll scope and client disposition semantics."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MESSAGES_JS = REPO / "static" / "messages.js"
BRAND_JS = REPO / "static" / "biggy-brand.js"
NODE = shutil.which("node")


class GovernedChatStartSyncPollTests(unittest.TestCase):
    def test_chat_start_sync_poll_declared_before_post_start_try(self) -> None:
        text = MESSAGES_JS.read_text(encoding="utf-8")
        decl = text.find("let chatStartSyncPoll=null;")
        chat_rid = text.find("let chatRequestId;", 0)
        post_start_try = text.find("try{", chat_rid)
        api_start = text.find("/api/chat/start", post_start_try)
        inner_decl = text.find("let chatStartSyncPoll=null;", post_start_try)
        self.assertGreater(decl, 0)
        self.assertGreater(post_start_try, decl)
        self.assertGreater(api_start, post_start_try)
        self.assertEqual(inner_decl, -1, "chatStartSyncPoll must not be redeclared inside post-start try")

    def test_chat_start_binds_request_before_poll(self) -> None:
        text = MESSAGES_JS.read_text(encoding="utf-8")
        bind = text.find("__biggyBindGovernedQuickAckPoll")
        poll = text.find("__biggyPollSyncProgress", bind)
        self.assertGreater(bind, 0)
        self.assertGreater(poll, bind)

    def test_brand_exports_bind_and_session_storage_disposition(self) -> None:
        text = BRAND_JS.read_text(encoding="utf-8")
        self.assertIn("window.__biggyBindGovernedQuickAckPoll", text)
        self.assertIn("hermes-governed-quick-ack-v1", text)
        self.assertIn("governedQuickAckMatchesBoundTurn", text)
        self.assertIn("routeOutputMuted", text)

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_messages_exports_chat_start_poll_helpers(self) -> None:
        text = MESSAGES_JS.read_text(encoding="utf-8")
        self.assertIn("function _armChatStartGovernedSyncPoll(", text)
        self.assertIn("function _releaseChatStartGovernedSyncPoll(", text)


class GovernedQuickAckJournalReadTests(unittest.TestCase):
    def test_unlocked_journal_read_respects_scope(self) -> None:
        import hashlib

        from api.governed_quick_ack import read_governed_quick_ack_journal_unlocked

        scope = "biggy:sess-journal"
        scope_hash = hashlib.sha256(scope.encode()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "conversation.json"
            path.write_text(
                json.dumps(
                    {
                        "requests": {
                            "req-j1": {
                                "scope_hash": scope_hash,
                                "governed_quick_ack": {
                                    "state": "queued_browser",
                                    "queued": True,
                                    "delivery_lane": "browser_client",
                                },
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            hit = read_governed_quick_ack_journal_unlocked(
                "req-j1",
                conversation_scope=scope,
                state_dir=root,
            )
            miss = read_governed_quick_ack_journal_unlocked(
                "req-j1",
                conversation_scope="biggy:other",
                state_dir=root,
            )
        self.assertEqual(hit.get("state"), "queued_browser")
        self.assertEqual(miss, {})


if __name__ == "__main__":
    unittest.main()
