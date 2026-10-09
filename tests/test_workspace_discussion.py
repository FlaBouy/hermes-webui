"""Shared Workspace Ask Biggy path (not discussion_only / keyword hacks)."""

from __future__ import annotations

import unittest
from pathlib import Path

from api.workspace_discussion import (
    bind_workspace_discussion_turn,
    find_assistant_reply,
    stamp_assistant_receipt,
    tag_user_turn_row,
    validate_workspace_snapshot,
    workspace_item_context_note,
)


class _Session:
    session_id = "sess-test"


class WorkspaceDiscussionModuleTests(unittest.TestCase):
    def test_validate_snapshot_rejects_extra_keys(self) -> None:
        snap = {
            "task_id": "t1",
            "title": "Item",
            "notes": "",
            "provenance": "workspace",
            "revision": 1,
            "extra": "nope",
        }
        self.assertIsNone(validate_workspace_snapshot(snap))

    def test_bind_turn_sets_session_attr(self) -> None:
        s = _Session()
        body = {
            "workspace_discussion": {
                "task_id": "t1",
                "title": "Item",
                "notes": "n",
                "provenance": "workspace",
                "revision": 2,
            },
            "request_id": "req-1",
            "message": "What is on my schedule today?",
        }
        self.assertIsNone(bind_workspace_discussion_turn(s, body))
        turn = getattr(s, "workspace_discussion_turn")
        self.assertEqual(turn["request_id"], "req-1")
        self.assertEqual(turn["snapshot"]["revision"], 2)

    def test_context_note_is_neutral_data_only(self) -> None:
        snap = {
            "task_id": "t1",
            "title": "Item",
            "notes": "",
            "provenance": "workspace",
            "revision": 0,
        }
        note = workspace_item_context_note(snap)
        self.assertIn("Workspace item context", note)
        self.assertNotIn("connection is working", note.lower())

    def test_find_reply_by_receipt_or_user_tag(self) -> None:
        record = {
            "request_id": "req-1",
            "snapshot": {"task_id": "t1", "revision": 3},
        }
        messages = [
            {"role": "user", "workspace_discussion_request_id": "req-1", "content": "q"},
            {"role": "assistant", "content": "answer via stream"},
        ]
        found = find_assistant_reply(messages, record)
        self.assertEqual(found["content"], "answer via stream")
        stamped = {"role": "assistant", "content": "fast", "voice_timing": {}}
        stamp_assistant_receipt(stamped, {"request_id": "req-1", "snapshot": {"task_id": "t1", "revision": 3}})
        messages2 = [stamped]
        found2 = find_assistant_reply(messages2, record)
        self.assertEqual(found2["content"], "fast")

    def test_routes_skip_isolated_handler(self) -> None:
        routes = Path(__file__).resolve().parents[1] / "api" / "routes.py"
        text = routes.read_text(encoding="utf-8")
        self.assertNotIn("_handle_workspace_gpt_discussion", text)
        self.assertIn("bind_workspace_discussion_turn", text)
        self.assertIn('"workspace_discussion" not in body', text)

    def test_messages_js_waits_for_stream_path(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "static" / "messages.js").read_text(encoding="utf-8")
        self.assertIn("_awaitWorkspaceDiscussionReply", js)
        self.assertIn("_workspaceDiscussionAssistantMessage", js)
        self.assertNotIn("!reply.biggy_fast_voice_route", js)

    def test_messages_js_single_post_and_review_refusal_release(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "static" / "messages.js").read_text(encoding="utf-8")
        self.assertIn("Reserve before the only POST", js)
        self.assertIn("biggyWorkspaceRetainRejectedDiscussion", js)
        self.assertIn("discussion_requires_review", js)
        self.assertIn("refusal.session_id===sid && refusal.request_id===requestId", js)
        self.assertIn("nothing has been resent", js.lower())

    def test_messages_js_normalizes_native_governed_pa_backend(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "static" / "messages.js").read_text(encoding="utf-8")
        self.assertIn("_workspaceDiscussionDeliveryFrom", js)
        self.assertIn("native_gpt_dynamic_tool", js)
        self.assertIn("execution_backend:'governed_pa'", js)
        self.assertIn("backend:'gpt'", js)

    def test_messages_js_workspace_discussion_poll_and_sync_progress(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "static" / "messages.js").read_text(encoding="utf-8")
        self.assertIn("_workspaceDiscussionPollDelayMs", js)
        self.assertIn("_armChatStartGovernedSyncPoll(sid,requestId)", js)
        self.assertIn("_releaseChatStartGovernedSyncPoll(chatStartSyncPoll,sid,requestId)", js)

    def test_messages_js_workspace_sync_poll_before_post(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "static" / "messages.js").read_text(encoding="utf-8")
        arm = js.index("chatStartSyncPoll=_armChatStartGovernedSyncPoll(sid,requestId);")
        post = js.index("await api('/api/chat/start'", arm)
        release = js.index("_releaseChatStartGovernedSyncPoll(chatStartSyncPoll,sid,requestId);", post)
        await_reply = js.index("_awaitWorkspaceDiscussionReply", release)
        self.assertLess(arm, post)
        self.assertLess(post, release)
        self.assertLess(release, await_reply)

    def test_messages_js_parent_session_bridge_accessor(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "static" / "messages.js").read_text(encoding="utf-8")
        self.assertIn("window.biggyWorkspaceParentSessionId", js)
        self.assertIn("S && S.session && S.session.session_id", js)
        self.assertIn("workspace-discuss-bridge-20261009d", js)

    def test_messages_js_refresh_returns_workspace_snapshot(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "static" / "messages.js").read_text(encoding="utf-8")
        self.assertIn("workspace_snapshot:record.snapshot", js)
        self.assertIn("workspace_snapshot:frozen", js)

    def test_messages_js_refresh_no_record_status(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "static" / "messages.js").read_text(encoding="utf-8")
        self.assertIn("status:'no_record'", js)

    def test_storage_retain_rejected_clears_pending_without_resend(self) -> None:
        storage = (
            Path(__file__).resolve().parents[1] / "static" / "workspace_discussion_storage.js"
        ).read_text(encoding="utf-8")
        self.assertIn("function retainRejected", storage)
        self.assertIn("discussion_requires_review", storage)
        self.assertIn("clearPending(ls, sid)", storage)
    def test_routes_workspace_gpt_primary_block(self) -> None:
        routes = Path(__file__).resolve().parents[1] / "api" / "routes.py"
        text = routes.read_text(encoding="utf-8")
        self.assertIn("workspace_governed_handoff=True", text)
        self.assertIn("gpt_primary_disabled", text)
        self.assertIn("workspace_governed_continue", text)

    def test_voice_route_defers_workspace_handoff_consumption(self) -> None:
        voice = Path(__file__).resolve().parents[1] / "api" / "biggy_voice_route.py"
        text = voice.read_text(encoding="utf-8")
        self.assertIn("workspace_governed_handoff", text)


    def test_validate_does_not_bind_session(self) -> None:
        from api.workspace_discussion import validate_workspace_discussion_body, WORKSPACE_TURN_ATTR, bind_workspace_discussion_turn

        class S:
            pass

        s = S()
        body = {
            "workspace_discussion": {
                "task_id": "t1",
                "title": "Item",
                "notes": "",
                "provenance": "workspace",
                "revision": 1,
            },
            "request_id": "req-a",
            "message": "hello",
        }
        self.assertIsNone(validate_workspace_discussion_body(body))
        self.assertFalse(hasattr(s, WORKSPACE_TURN_ATTR))
        bind_workspace_discussion_turn(s, body)
        self.assertEqual(getattr(s, WORKSPACE_TURN_ATTR)["request_id"], "req-a")

    def test_find_reply_ignores_old_assistant_without_user_tag(self) -> None:
        from api.workspace_discussion import find_assistant_reply

        record = {"request_id": "req-1", "snapshot": {"task_id": "t1", "revision": 0}}
        messages = [
            {"role": "assistant", "content": "stale answer"},
            {"role": "user", "workspace_discussion_request_id": "req-1", "content": "q"},
            {"role": "assistant", "content": "fresh answer"},
        ]
        found = find_assistant_reply(messages, record)
        self.assertEqual(found["content"], "fresh answer")

    def test_find_reply_stops_at_next_user(self) -> None:
        from api.workspace_discussion import find_assistant_reply

        record = {"request_id": "req-1", "snapshot": {"task_id": "t1", "revision": 0}}
        messages = [
            {"role": "user", "workspace_discussion_request_id": "req-1", "content": "q"},
            {"role": "user", "content": "other question"},
            {"role": "assistant", "content": "wrong turn"},
        ]
        self.assertIsNone(find_assistant_reply(messages, record))

    def test_stamp_only_after_tagged_user(self) -> None:
        from api.workspace_discussion import WORKSPACE_TURN_ATTR, stamp_latest_assistant_receipt

        class S:
            messages = [
                {"role": "assistant", "content": "old"},
                {"role": "user", "workspace_discussion_request_id": "req-9", "content": "q"},
                {"role": "assistant", "content": "bound"},
            ]

        turn = {
            "request_id": "req-9",
            "snapshot": {"task_id": "t1", "revision": 1, "title": "", "notes": "", "provenance": ""},
            "snapshot_hash": "abc",
        }
        setattr(S, WORKSPACE_TURN_ATTR, turn)
        self.assertTrue(stamp_latest_assistant_receipt(S))
        self.assertEqual(S.messages[2]["voice_timing"]["request_id"], "req-9")
        self.assertFalse(hasattr(S, WORKSPACE_TURN_ATTR))

    def test_routes_validate_before_bind(self) -> None:
        routes = Path(__file__).resolve().parents[1] / "api" / "routes.py"
        chunk = routes.read_text(encoding="utf-8")
        idx = chunk.index("validate_workspace_discussion_body")
        bind_idx = chunk.index("bind_workspace_discussion_turn(s, body)", idx)
        busy_idx = chunk.index("Biggy is busy", idx)
        self.assertLess(busy_idx, bind_idx)

    def test_messages_chat_start_uses_long_timeout_and_no_retries(self) -> None:
        messages = Path(__file__).resolve().parents[1] / "static" / "messages.js"
        text = messages.read_text(encoding="utf-8")
        self.assertIn("const BIGGY_CHAT_START_TIMEOUT_MS=180000", text)
        self.assertIn("retries:0", text.replace(" ", ""))
        self.assertIn("...BIGGY_CHAT_START_API_OPTS", text)
        self.assertIn("_chatStartTimedOut", text)
        timeout_idx = text.index("if(_chatStartTimedOut(e))")
        restore_idx = text.index("_restoreComposerDraftAfterFailedSend", timeout_idx)
        self.assertGreater(restore_idx, timeout_idx)

    def test_fast_voice_completion_skips_autoread_when_server_queued(self) -> None:
        js = Path(__file__).resolve().parents[1] / "static" / "biggy_fast_voice_completion.js"
        text = js.read_text(encoding="utf-8")
        self.assertIn("startData.tts_server_queued || startData.tts_final_queued", text)

    def test_ui_auto_read_includes_governed_argus_response(self) -> None:
        ui = Path(__file__).resolve().parents[1] / "static" / "ui.js"
        text = ui.read_text(encoding="utf-8")
        self.assertIn("argusGoverned", text)
        self.assertIn("row.argus_response", text)

    def test_messages_pre_submit_refusal_requires_correlation(self) -> None:
        messages = Path(__file__).resolve().parents[1] / "static" / "messages.js"
        text = messages.read_text(encoding="utf-8")
        self.assertIn("refusal.session_id && ctx.sessionId", text)
        self.assertIn("refusal.request_id && ctx.requestId", text)
        self.assertIn("_isPreSubmitGptRoutingRefusal(refusal,{sessionId:activeSid,requestId:chatRequestId})", text)
        self.assertIn("_isPreSubmitGptRoutingRefusal(refusal,{sessionId:sid,requestId})", text)


if __name__ == "__main__":
    unittest.main()
