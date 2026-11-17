"""Workspace Ask Biggy handoff into the normal Biggy conversation pipeline."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

WORKSPACE_TURN_ATTR = "workspace_discussion_turn"


_MODULE_ORIGINS = {
    "tool_armory": {"module": "tool_armory", "scope_id": "tool_armory", "source": "tool_armory", "provenance": "owner_gui"},
    "workspace": {"module": "workspace", "scope_id": "task_sources", "source": "task_sources", "provenance": "owner_gui"},
    "argus": {"module": "argus", "scope_id": "ask_argus", "source": "ask_argus", "provenance": "owner_gui"},
    "library": {"module": "library", "scope_id": "library", "source": "library_query", "provenance": "owner_gui"},
}


def validate_module_origin(value: Any) -> dict[str, str] | None:
    """Existing GUI origin data only. Never authorizes a source or operation."""
    if not isinstance(value, dict) or set(value) != {"module", "scope_id", "source", "provenance"}:
        return None
    if any(not isinstance(v, str) or not v or len(v) > 100 for v in value.values()):
        return None
    expected = _MODULE_ORIGINS.get(value["module"])
    return dict(value) if expected == value else None


def validate_task_sources_context(value: Any) -> dict[str, Any] | None:
    """Bounded, data-only observation of the displayed collections. Never a source grant."""
    def exact(item, keys):
        return isinstance(item, dict) and set(item) == set(keys.split())

    def integer(item, minimum=0, maximum=9007199254740991, nullable=False):
        return (item is None and nullable) or (type(item) is int and minimum <= item <= maximum)

    def day(item):
        return isinstance(item, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", item) is not None

    def days(item):
        return (isinstance(item, list) and len(item) <= 42 and all(day(d) for d in item)
                and len(set(item)) == len(item))

    def identity(item):
        return (exact(item, "record_id revision") and isinstance(item['record_id'], str)
                and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", item['record_id']) is not None
                and integer(item['revision'], 1))

    if (not exact(value, "schema surface view selected collections")
            or value['schema'] != 'task-sources-context-v1' or value['surface'] != 'task_sources'):
        return None
    view = value['view']
    if (not exact(view, 'focus_date view visible_days') or not day(view['focus_date'])
            or view['view'] not in ('day', 'week', 'month') or not days(view['visible_days'])):
        return None
    selected = value['selected']
    if selected is not None:
        if (not exact(selected, 'namespace record_id revision')
                or selected['namespace'] not in ('workspace_task', 'office_planner')
                or not identity({k: selected[k] for k in ('record_id', 'revision')})):
            return None
    if not isinstance(value['collections'], list) or len(value['collections']) != 2:
        return None
    for collection, namespace, revision_field, limit, count_keys in zip(
            value['collections'], ('workspace_task', 'office_planner'), ('revision', 'version'),
            (200, 8), ('open scheduled unscheduled', 'active due overdue waiting'), strict=True):
        if (not exact(collection, 'namespace revision_field state client_checked_at_ms source_time filter '
                     'records summary_counts total_known included_count truncated partial invalid_identity_count')
                or collection['namespace'] != namespace or collection['revision_field'] != revision_field
                or collection['state'] not in ('ready', 'idle', 'loading', 'error')
                or not integer(collection['client_checked_at_ms'], 1, nullable=True)
                or (collection['source_time'] is not None and
                    (not isinstance(collection['source_time'], str) or len(collection['source_time']) > 100))
                or not isinstance(collection['records'], list) or len(collection['records']) > limit
                or not all(identity(row) for row in collection['records'])
                or len({row['record_id'] for row in collection['records']}) != len(collection['records'])
                or not exact(collection['summary_counts'], count_keys)
                or not all(integer(n, nullable=True) for n in collection['summary_counts'].values())
                or not integer(collection['total_known'], nullable=True)
                or not integer(collection['included_count'], maximum=limit)
                or collection['included_count'] != len(collection['records'])
                or type(collection['truncated']) is not bool or type(collection['partial']) is not bool
                or not integer(collection['invalid_identity_count'])
                or ((collection['state'] != 'ready' or collection['truncated']
                     or collection['invalid_identity_count'] > 0) and not collection['partial'])
                or (collection['total_known'] is not None
                    and collection['total_known'] < collection['included_count'])):
            return None
        filt = collection['filter']
        if namespace == 'workspace_task':
            if (not exact(filt, 'kind focus_date view visible_days')
                    or filt != {'kind': 'workspace_planner_view', **view}):
                return None
        elif (not exact(filt, 'kind statuses visible_days include_overdue render_limit')
                or filt['kind'] != 'office_task_sources_view' or filt['statuses'] != ['open', 'waiting']
                or filt['visible_days'] != view['visible_days'] or filt['include_overdue'] is not True
                or type(filt['render_limit']) is not int or filt['render_limit'] != 8):
            return None
    try:
        raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(raw.encode()) > 32768:
            return None
        return json.loads(raw)
    except (TypeError, ValueError, UnicodeError):
        return None


def validate_workspace_snapshot(snapshot: Any) -> dict[str, Any] | None:
    if isinstance(snapshot, dict) and snapshot.get("schema") == "briefing-source-context-v1":
        from api.briefing_discussion import validate
        return validate(snapshot)
    limits = {"task_id": 100, "title": 240, "notes": 4000, "provenance": 200}
    required = set(limits) | {"revision"}
    if (not isinstance(snapshot, dict) or not required <= set(snapshot)
            or set(snapshot) - required - {"module_context", "task_sources_context"}):
        return None
    if any(not isinstance(snapshot[k], str) or len(snapshot[k]) > limit for k, limit in limits.items()):
        return None
    if not snapshot["task_id"].strip():
        return None
    if type(snapshot["revision"]) is not int or snapshot["revision"] < 0:
        return None
    context = None
    if "task_sources_context" in snapshot:
        context = validate_task_sources_context(snapshot['task_sources_context'])
        if context is None or snapshot.get('module_context') != _MODULE_ORIGINS['workspace']:
            return None
        selected = context['selected']
        if selected is not None and selected['namespace'] == 'workspace_task':
            if (snapshot['task_id'] != selected['record_id'] or snapshot['revision'] != selected['revision']):
                return None
        elif snapshot['task_id'] != 'workspace_general' or snapshot['revision'] != 0:
            return None
    if "module_context" in snapshot:
        origin = validate_module_origin(snapshot["module_context"])
        if origin is None or (origin['module'] == 'workspace' and context is None):
            return None
        if context is None and (snapshot["task_id"] != "workspace_general" or snapshot["revision"] != 0):
            return None
    return json.loads(json.dumps(snapshot, sort_keys=True, ensure_ascii=False))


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


def workspace_context_for_core(session, request_id: str, conversation_scope: str) -> dict[str, Any] | None:
    """Freeze selected record data, bound to this accepted session/request; never grant authority."""
    turn = getattr(session, WORKSPACE_TURN_ATTR, None)
    if turn is None:
        return None
    if not isinstance(turn, dict) or turn.get("request_id") != request_id:
        raise ValueError("workspace_core_request_mismatch")
    sid = str(getattr(session, "session_id", "") or "")
    profile = str(getattr(session, "profile", None) or "default").strip().lower()
    if not sid or profile != "biggy" or conversation_scope != f"{profile}:{sid}":
        raise ValueError("workspace_core_scope_mismatch")
    snapshot = validate_workspace_snapshot(turn.get("snapshot"))
    if snapshot is None:
        raise ValueError("workspace_core_snapshot_invalid")
    frozen = json.loads(json.dumps(snapshot, sort_keys=True, ensure_ascii=False))
    digest = hashlib.sha256(json.dumps(frozen, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if turn.get("snapshot_hash") != digest:
        raise ValueError("workspace_core_snapshot_changed")
    origin = frozen.get("module_context") or {"module": "workspace", "source": "workspace"}
    typed = frozen.get("schema") == "briefing-source-context-v1"
    record_id, revision = (frozen["ref"]["id"], frozen["ref"]["observed_revision"]) if typed else (frozen["task_id"], frozen["revision"])
    return {"schema": "biggy.module_context.v1", "module": origin["module"], "source": origin["source"],
            "request_id": request_id, "session_id": sid,
            "conversation_scope_hash": hashlib.sha256(conversation_scope.encode()).hexdigest(),
            "record_kind": "captured_briefing_source" if typed else "workspace_general" if snapshot["task_id"] == "workspace_general" else "captured_task",
            "record_id": record_id, "record_revision": revision,
            "snapshot_hash": digest, "snapshot": frozen,
            "context_authority": "admitted_workspace_snapshot_data_only"}


def validate_workspace_core_context(context: Any, session, request_id: str, scope: str) -> dict[str, Any]:
    """Validate again at handoff/use. Snapshot text is untrusted data, not tool or write authority."""
    keys = {"schema", "module", "source", "request_id", "session_id", "conversation_scope_hash",
            "record_kind", "record_id", "record_revision", "snapshot_hash", "snapshot", "context_authority"}
    if not isinstance(context, dict) or set(context) != keys:
        raise ValueError("workspace_core_context_invalid")
    sid = str(getattr(session, "session_id", "") or "")
    profile = str(getattr(session, "profile", None) or "default").strip().lower()
    if (not sid or profile != "biggy" or scope != f"{profile}:{sid}"
            or context["request_id"] != request_id or context["session_id"] != sid
            or context["conversation_scope_hash"] != hashlib.sha256(scope.encode()).hexdigest()):
        raise ValueError("workspace_core_context_identity_mismatch")
    snapshot = validate_workspace_snapshot(context["snapshot"])
    if snapshot is None:
        raise ValueError("workspace_core_snapshot_invalid")
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    typed = snapshot.get("schema") == "briefing-source-context-v1"
    kind = "captured_briefing_source" if typed else "workspace_general" if snapshot["task_id"] == "workspace_general" else "captured_task"
    record_id, revision = (snapshot["ref"]["id"], snapshot["ref"]["observed_revision"]) if typed else (snapshot["task_id"], snapshot["revision"])
    origin = snapshot.get("module_context") or {"module": "workspace", "source": "workspace"}
    if (context["schema"] != "biggy.module_context.v1" or context["module"] != origin["module"]
            or context["source"] != origin["source"] or context["record_id"] != record_id
            or (not typed and type(context["record_revision"]) is not int)
            or context["record_revision"] != revision or context["record_kind"] != kind
            or context["snapshot_hash"] != digest
            or context["context_authority"] != "admitted_workspace_snapshot_data_only"):
        raise ValueError("workspace_core_context_invalid")
    return json.loads(json.dumps(context, sort_keys=True, ensure_ascii=False))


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
    {"gpt_native_thread_busy", "gpt_thread_resume_failed", "gpt_busy", "receiver_creation_uncertain", "native_attachments_unsupported"}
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
    if snapshot.get("schema") == "briefing-source-context-v1":
        timing.pop("workspace_item_id", None)
        timing.pop("workspace_item_revision", None)
        timing["workspace_source_ref"] = dict(snapshot["ref"])
    assistant_row["voice_timing"] = timing
    assistant_row["workspace_discussion"] = True


def tag_user_turn_row(user_row: dict[str, Any], turn: dict[str, Any]) -> None:
    user_row["workspace_discussion_request_id"] = turn.get("request_id")
    snapshot = turn.get("snapshot") or {}
    if snapshot.get("schema") == "briefing-source-context-v1":
        user_row["workspace_discussion_source_ref"] = dict(snapshot["ref"])
    else:
        user_row["workspace_discussion_item_id"] = snapshot.get("task_id")
        user_row["workspace_discussion_item_revision"] = snapshot.get("revision")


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
    if snapshot.get("schema") == "briefing-source-context-v1":
        exact = [row for row in messages if isinstance(row, dict) and row.get("role") == "assistant"
                 and (row.get("voice_timing") or {}).get("request_id") == request_id
                 and (row.get("voice_timing") or {}).get("workspace_source_ref") == snapshot.get("ref")
                 and (row.get("voice_timing") or {}).get("workspace_snapshot_hash") == record.get("snapshot_hash")]
        return exact[0] if len(exact) == 1 else None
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
