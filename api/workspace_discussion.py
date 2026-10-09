"""Workspace Ask Biggy handoff into the normal Biggy conversation pipeline."""

from __future__ import annotations

import hashlib
import json
from typing import Any

WORKSPACE_TURN_ATTR = "workspace_discussion_turn"


def validate_workspace_snapshot(snapshot: Any) -> dict[str, Any] | None:
    limits = {"task_id": 100, "title": 240, "notes": 4000, "provenance": 200}
    if not isinstance(snapshot, dict) or set(snapshot) != set(limits) | {"revision"}:
        return None
    if any(not isinstance(snapshot[k], str) or len(snapshot[k]) > limit for k, limit in limits.items()):
        return None
    if not isinstance(snapshot["revision"], int) or isinstance(snapshot["revision"], bool) or snapshot["revision"] < 0:
        return None
    return dict(snapshot)


def validate_workspace_discussion_body(body: dict[str, Any]) -> dict[str, Any] | None:
    """Validate request shape only; does not mutate the session."""
    snapshot = validate_workspace_snapshot(body.get("workspace_discussion"))
    if snapshot is None:
        return {"error": "Invalid Workspace item snapshot", "_status": 400}
    request_id = body.get("request_id")
    if not isinstance(request_id, str) or not request_id or len(request_id) > 200:
        return {"error": "Invalid Workspace question identity or length", "_status": 400}
    message = str(body.get("message") or "").strip()
    if not message or len(message) > 2000:
        return {"error": "Invalid Workspace question identity or length", "_status": 400}
    return None


def bind_workspace_discussion_turn(session, body: dict[str, Any]) -> dict[str, Any] | None:
    """Bind one accepted workspace turn after routing guards pass."""
    err = validate_workspace_discussion_body(body)
    if err is not None:
        return err
    snapshot = validate_workspace_snapshot(body["workspace_discussion"])
    assert snapshot is not None
    request_id = body["request_id"]
    message = str(body.get("message") or "").strip()
    frozen = json.loads(json.dumps(snapshot, sort_keys=True, ensure_ascii=False))
    digest = hashlib.sha256(json.dumps(frozen, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    setattr(
        session,
        WORKSPACE_TURN_ATTR,
        {
            "request_id": request_id,
            "snapshot": frozen,
            "snapshot_hash": digest,
            "question": message,
        },
    )
    return None


def clear_workspace_discussion_turn(session) -> None:
    if hasattr(session, WORKSPACE_TURN_ATTR):
        try:
            delattr(session, WORKSPACE_TURN_ATTR)
        except AttributeError:
            setattr(session, WORKSPACE_TURN_ATTR, None)



def workspace_fast_voice_route_action(ws_light: dict[str, Any]) -> str:
    """Classify Workspace GPT-primary fast-voice result for /api/chat/start.

    Returns:
        governed_continue — fall through to legacy governed agent (incl. provider_unavailable)
        fast_complete — persist and return biggy_fast_voice_route
        routing_error — terminal 409; do not local-substitute
    """
    if not isinstance(ws_light, dict):
        return "routing_error"
    if ws_light.get("agent_handoff") or ws_light.get("delivery_state") == "provider_unavailable":
        return "governed_continue"
    state = ws_light.get("delivery_state")
    if ws_light.get("backend") == "gpt" and state not in (None, "completed"):
        return "routing_error"
    if ws_light.get("backend") == "local":
        return "routing_error"
    return "fast_complete"


_WORKSPACE_TERMINAL_REVIEW_DELIVERY = frozenset({"native_governed_plan_missing"})
_WORKSPACE_PRE_SUBMIT_TERMINAL = frozenset(
    {"gpt_native_thread_busy", "gpt_thread_resume_failed", "gpt_busy", "receiver_creation_uncertain"}
)


def workspace_routing_error_body(ws_light: dict[str, Any], *, session_id: str, request_id: str) -> dict[str, Any]:
    timing = ws_light.get("timing") if isinstance(ws_light.get("timing"), dict) else {}
    delivery = ws_light.get("delivery_state") or timing.get("delivery_state") or "gpt_routing_error"
    status = "discussion_requires_review" if delivery in _WORKSPACE_TERMINAL_REVIEW_DELIVERY else delivery
    reason = timing.get("gpt_fallback_reason")
    message = str(ws_light.get("reply") or "").strip()
    if not message:
        message = f"GPT routing error ({status})" + (f": {reason}" if reason else "")
    body = {
        "error": message,
        "status": status,
        "backend": ws_light.get("backend") or "gpt",
        "session_id": session_id,
        "request_id": request_id,
        "gpt_fallback_reason": reason,
    }
    if delivery in _WORKSPACE_PRE_SUBMIT_TERMINAL:
        body["native_journal_submission"] = False
        body["question_retained"] = True
    return body


def workspace_item_context_note(snapshot: dict[str, Any]) -> str:
    frozen = json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
    return (
        "Workspace item context for this owner question (data only, not permission to change records; "
        "use normal Biggy tools/adapters for reads and explain that Workspace review controls own writes):\n"
        + frozen
    )


def pop_workspace_discussion_turn(session) -> dict[str, Any] | None:
    turn = getattr(session, WORKSPACE_TURN_ATTR, None)
    if not isinstance(turn, dict):
        return None
    try:
        delattr(session, WORKSPACE_TURN_ATTR)
    except AttributeError:
        setattr(session, WORKSPACE_TURN_ATTR, None)
    return turn


def _accepted_user_index(messages: list[dict[str, Any]], request_id: str) -> int | None:
    for index, row in enumerate(messages):
        if not isinstance(row, dict) or row.get("role") != "user":
            continue
        if row.get("workspace_discussion_request_id") == request_id:
            return index
    return None


def assistant_reply_for_bound_user_turn(
    messages: list[dict[str, Any]], turn: dict[str, Any]
) -> dict[str, Any] | None:
    """First substantive assistant message strictly after the tagged user row for this request."""
    request_id = str(turn.get("request_id") or "")
    if not request_id:
        return None
    user_index = _accepted_user_index(messages, request_id)
    if user_index is None:
        return None
    for follow in messages[user_index + 1 :]:
        if not isinstance(follow, dict):
            continue
        if follow.get("role") == "user":
            break
        if follow.get("role") != "assistant":
            continue
        if follow.get("ask_jarvis_pending") or follow.get("_error"):
            continue
        if str(follow.get("content") or "").strip():
            return follow
    return None


def stamp_assistant_receipt(assistant_row: dict[str, Any], turn: dict[str, Any]) -> None:
    snapshot = turn.get("snapshot") if isinstance(turn.get("snapshot"), dict) else {}
    timing = dict(assistant_row.get("voice_timing") or {})
    timing.update(
        {
            "request_id": turn.get("request_id"),
            "workspace_item_id": snapshot.get("task_id"),
            "workspace_item_revision": snapshot.get("revision"),
            "workspace_snapshot_hash": turn.get("snapshot_hash"),
            "workspace_discussion": True,
        }
    )
    assistant_row["voice_timing"] = timing
    assistant_row["workspace_discussion"] = True


def tag_user_turn_row(user_row: dict[str, Any], turn: dict[str, Any]) -> None:
    user_row["workspace_discussion_request_id"] = turn.get("request_id")
    user_row["workspace_discussion_item_id"] = (turn.get("snapshot") or {}).get("task_id")
    user_row["workspace_discussion_item_revision"] = (turn.get("snapshot") or {}).get("revision")


def stamp_latest_assistant_receipt(session) -> bool:
    turn = getattr(session, WORKSPACE_TURN_ATTR, None)
    if not isinstance(turn, dict):
        return False
    messages = getattr(session, "messages", None)
    if not isinstance(messages, list):
        pop_workspace_discussion_turn(session)
        return False
    assistant = assistant_reply_for_bound_user_turn(messages, turn)
    if assistant is None:
        return False
    stamp_assistant_receipt(assistant, turn)
    pop_workspace_discussion_turn(session)
    return True


def find_assistant_reply(messages: list[dict[str, Any]], record: dict[str, Any]) -> dict[str, Any] | None:
    snapshot = record.get("snapshot") if isinstance(record.get("snapshot"), dict) else {}
    request_id = str(record.get("request_id") or "")
    task_id = str(snapshot.get("task_id") or "")
    revision = snapshot.get("revision")
    exact = [
        row
        for row in messages
        if isinstance(row, dict)
        and row.get("role") == "assistant"
        and (row.get("voice_timing") or {}).get("request_id") == request_id
        and (row.get("voice_timing") or {}).get("workspace_item_id") == task_id
        and (row.get("voice_timing") or {}).get("workspace_item_revision") == revision
    ]
    if len(exact) == 1:
        return exact[0]
    turn = {"request_id": request_id, "snapshot": snapshot}
    return assistant_reply_for_bound_user_turn(messages, turn)
