"""Biggy's personal-assistant tools for his agent lane.

Rick, 2026-09-26: Biggy has direct control of the GUI's personal-assistant
functions (mail, calendar, texts, calls, office planner, notes) with no
per-action approval.  Worker cards are for construction only.  Each write is
appended to an audit log that records the action and target, never bodies.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable

logger = logging.getLogger(__name__)

TOOLSET = "biggy_pa"
AUDIT_FILE = "biggy-pa-actions.jsonl"
_lock = threading.Lock()
_registered = False

_DIRECT = ("Rick has given you direct authority over this personal-assistant function: act when he asks, "
           "without asking him to confirm again, then tell him plainly what you did. ")
_TIME = "ISO 8601 with offset, e.g. 2026-09-28T15:30:00-05:00 (Rick is in US Central time)."


def _audit(tool: str, target: str, result: dict) -> None:
    try:
        from api.config import STATE_DIR

        row = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "tool": tool,
               "target": str(target or "")[:200], "ok": bool(result.get("ok", "error" not in result)),
               "status": str(result.get("status") or "")[:60], "error": str(result.get("error") or "")[:200]}
        with _lock, open(STATE_DIR / AUDIT_FILE, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
    except Exception:
        logger.exception("Biggy PA audit write failed")


def _call(tool: str, fn: Callable[[], Any], *, target: str | None = None) -> str:
    try:
        result = fn()
        result = result if isinstance(result, dict) else {"ok": True, "result": result}
    except (PermissionError, ValueError, RuntimeError, LookupError) as exc:
        result = {"ok": False, "error": str(exc)[:300]}
    except Exception as exc:
        logger.exception("Biggy PA tool %s failed", tool)
        result = {"ok": False, "error": f"{tool} failed ({type(exc).__name__})"}
    if target is not None:
        _audit(tool, target, result)
    return json.dumps(result, default=str)


def _fields(args: dict, *names: str) -> dict:
    return {k: args[k] for k in names if args.get(k) not in (None, "")}


# ── Mail ────────────────────────────────────────────────────────────────────

def mail_search(args, **_):
    from api.biggy_pa_sources import mail_search as search
    return _call("pa_mail_search", lambda: search(args.get("query", "")))


def mail_read(args, **_):
    from api.biggy_pa_sources import mail_thread
    return _call("pa_mail_read", lambda: mail_thread(args.get("thread_id")))


def mail_send(args, **_):
    from api.biggy_pa_sources import create_mail_draft, send_mail_draft

    def run():
        draft = create_mail_draft(_fields(args, "to", "cc", "subject", "body"))
        sent = send_mail_draft({"draft_id": draft["draft"]["id"], "confirmed": True})
        return {**sent, "to": draft["draft"]["to"], "subject": draft["draft"]["subject"]}
    return _call("pa_mail_send", run, target=f"{args.get('to')} | {args.get('subject')}")


def mail_draft(args, **_):
    from api.biggy_pa_sources import create_mail_draft
    return _call("pa_mail_draft", lambda: create_mail_draft(_fields(args, "to", "cc", "subject", "body")),
                 target=f"{args.get('to')} | {args.get('subject')}")


def mail_draft_send(args, **_):
    from api.biggy_pa_sources import send_mail_draft
    return _call("pa_mail_draft_send", lambda: send_mail_draft({"draft_id": args.get("draft_id"), "confirmed": True}),
                 target=f"draft {args.get('draft_id')}")


def mail_draft_discard(args, **_):
    from api.biggy_pa_sources import discard_mail_draft
    return _call("pa_mail_draft_discard", lambda: discard_mail_draft({"draft_id": args.get("draft_id"), "confirmed": True}),
                 target=f"draft {args.get('draft_id')}")


# ── Calendar ────────────────────────────────────────────────────────────────

def calendar_list(args, **_):
    from api.biggy_pa_sources import calendar_snapshot

    def run():
        cal = calendar_snapshot(args.get("start", ""), args.get("end", ""), selected_only=True)
        keep = ("id", "summary", "start", "end", "location", "calendar_summary", "calendar_id", "status", "description")
        return {"ok": bool(cal.get("connected")), "range": cal.get("range"), "error": cal.get("error") or "",
                "events": [{k: e.get(k) for k in keep if e.get(k)} for e in cal.get("events") or []][:60],
                "note": "Only events on the primary calendar can be updated or deleted."}
    return _call("pa_calendar_list", run)


def calendar_create(args, **_):
    from api.biggy_pa_sources import create_calendar_event
    return _call("pa_calendar_create",
                 lambda: create_calendar_event(_fields(args, "summary", "start", "end", "location", "description")),
                 target=f"{args.get('summary')} @ {args.get('start')}")


def calendar_update(args, **_):
    from api.biggy_pa_sources import update_calendar_event
    return _call("pa_calendar_update",
                 lambda: update_calendar_event(_fields(args, "event_id", "summary", "start", "end", "location", "description")),
                 target=f"event {args.get('event_id')}")


def calendar_delete(args, **_):
    from api.biggy_pa_sources import delete_calendar_event
    return _call("pa_calendar_delete", lambda: delete_calendar_event({"event_id": args.get("event_id"), "confirmed": True}),
                 target=f"event {args.get('event_id')}")


# ── Phone ───────────────────────────────────────────────────────────────────

def phone_contacts(args, **_):
    from api.biggy_phone import phone_status
    return _call("pa_phone_contacts", lambda: {"ok": True, "contacts": phone_status().get("contacts") or {}})


def phone_history(args, **_):
    from api.biggy_phone import phone_history as history
    return _call("pa_phone_history", lambda: history(int(args.get("limit") or 20)))


def text_send(args, **_):
    from api.biggy_phone import send_sms
    return _call("pa_text_send", lambda: send_sms({"to": args.get("to"), "body": args.get("body"), "confirmed": True}),
                 target=str(args.get("to")))


def call_start(args, **_):
    from api.biggy_phone import start_call
    return _call("pa_call_start", lambda: start_call({"to": args.get("to"), "confirmed": True}), target=str(args.get("to")))


# ── Office planner ──────────────────────────────────────────────────────────

_TASK_FIELDS = ("title", "notes", "project", "waiting_on", "due", "priority", "status", "recurrence", "estimate")


def planner_list(args, **_):
    from api.office_planner import store
    return _call("pa_planner_list", lambda: {"ok": True, **store().snapshot()})


def planner_create(args, **_):
    from api.office_planner import store
    return _call("pa_planner_create", lambda: store().act({"action": "create", "task": _fields(args, *_TASK_FIELDS)}),
                 target=str(args.get("title")))


def planner_change(args, **_):
    from api.office_planner import store

    def run():
        planner = store()
        task = next((t for t in planner.snapshot().get("tasks") or [] if t.get("id") == args.get("id")), None)
        if task is None:
            raise LookupError("Planner task not found; list the planner for current ids")
        action = args.get("action") or "update"
        request = {"action": action, "id": task["id"], "version": task.get("version")}
        if action == "update":
            request["task"] = {**{k: task[k] for k in _TASK_FIELDS if k in task}, **_fields(args, *_TASK_FIELDS)}
        if action == "snooze":
            request["minutes"] = int(args.get("minutes") or 60)
        return planner.act(request)
    return _call("pa_planner_change", run, target=f"{args.get('action') or 'update'} {args.get('id')}")


# ── Notes (Obsidian vault) ──────────────────────────────────────────────────

def notes_search(args, **_):
    from api.biggy_notes import store
    return _call("pa_notes_search", lambda: {"ok":True, **store().snapshot(query=args.get("query", ""))})


def notes_read(args, **_):
    from api.biggy_notes import store
    return _call("pa_notes_read", lambda: {"ok":True,"note":store().read(args.get("id"))})


def notes_create(args, **_):
    from api.biggy_notes import store
    return _call("pa_notes_create", lambda: store().act({"action":"create","note":_fields(args,"title","body","folder_id","links")}), target=args.get("title"))


def notes_update(args, **_):
    from api.biggy_notes import store
    return _call("pa_notes_update", lambda: store().act({"action":"update","id":args.get("id"),"version":args.get("version"),"note":_fields(args,"title","body","folder_id","links")}), target=args.get("id"))


def notes_delete(args, **_):
    from api.biggy_notes import store
    return _call("pa_notes_delete", lambda: store().act({"action":"delete","id":args.get("id"),"version":args.get("version")}), target=args.get("id"))


def notes_restore(args, **_):
    from api.biggy_notes import store
    return _call("pa_notes_restore", lambda: store().act({"action":"restore","id":args.get("id"),"version":args.get("version")}), target=args.get("id"))


# ── Cursor link (remote construction handoff and messages) ────────────────────

def cursor_task_prepare(args, **_):
    from api import biggy_cursor_link
    return _call("pa_cursor_task_prepare", lambda: biggy_cursor_link.prepare(
        args.get("title", ""), args.get("repository", ""), args.get("instructions", "")), target=str(args.get("title")))


def cursor_task_status(args, **_):
    from api import biggy_cursor_link
    return _call("pa_cursor_task_status", lambda: {"ok": True, "tasks": biggy_cursor_link.task_status(str(args.get("task_id") or ""))})


def cursor_message_send(args, **_):
    from api import biggy_cursor_link
    return _call("pa_cursor_message_send", lambda: biggy_cursor_link.post(
        "biggy", args.get("text", ""), reply_to=str(args.get("reply_to") or ""), task_id=str(args.get("task_id") or "")),
        target="cursor")


def cursor_messages(args, **_):
    from api import biggy_cursor_link
    return _call("pa_cursor_messages", lambda: {"ok": True, "messages": biggy_cursor_link.inbox(
        "biggy", unread_only=False, limit=int(args.get("limit") or 10))})


def _p(**props):
    required = [k for k, v in props.items() if v.pop("required", False)]
    return {"type": "object", "properties": props, "required": required}


def _s(desc, required=False):
    return {"type": "string", "description": desc, "required": required}


def media_status(args, **_):
    from api import biggy_media
    return _call('pa_media_status', biggy_media.snapshot)


def media_control(args, **_):
    from api import biggy_media
    return _call('pa_media_control', lambda: biggy_media.control(
        args.get('target'), args.get('action'), args.get('value')), target=args.get('target'))


def music_library(args, **_):
    from api import biggy_music
    return _call('pa_music_library', lambda: biggy_music.library(args.get('query', '')))


TOOLS: list[tuple[str, str, dict, Callable]] = [
    ('pa_music_library', 'Search the local Navidrome music library by artist, album or song; empty query lists a limited selection. '
     'This is local music, not a subscription catalog. Empty results mean no matching indexed files. Does not start playback. '
     'Open AUDIO → Music library for the browser player; HEOS transfer is not yet connected.',
     _p(query=_s('Artist, album or song search; optional')), music_library),

    ('pa_media_status', 'Read available HEOS speaker names, playback state, volume, mute and groups. No playback changes.',
     _p(), media_status),
    ('pa_media_control', 'Control a specific HEOS speaker when Rick asks. Read pa_media_status first and use its exact speaker name or ID. '
     'Never guess a room or target. Actions: play/pause/stop preserve the queue, volume uses integer 0–100, mute uses boolean. '
     'This controls existing playback only; music search, playlists, grouping, AVR input and TTS ducking are not supported. '
     'Do not retry an uncertain result. Report device readback, not audible or physical acceptance.',
     _p(target=_s('Exact speaker name or ID from pa_media_status', True),
        action={'type': 'string', 'enum': ['play', 'pause', 'stop', 'volume', 'mute'], 'required': True},
        value={'type': ['integer', 'boolean'], 'description': 'Volume integer 0–100 or mute true/false; omit for play/pause/stop'}), media_control),
    ("pa_mail_search", "Search Rick's Gmail (Gmail query syntax). Returns headers, snippets and thread ids.",
     _p(query=_s("Gmail search query", True)), mail_search),
    ("pa_mail_read", "Read a full Gmail thread by thread id.", _p(thread_id=_s("Gmail thread id", True)), mail_read),
    ("pa_mail_send", _DIRECT + "Send an email from Rick's Gmail. Only when replying to an existing email, use 'Re: <original subject>' (it goes out as a new thread).",
     _p(to=_s("Comma-separated recipient addresses", True), cc=_s("Comma-separated cc addresses"),
        subject=_s("Subject", True), body=_s("Plain-text body", True)), mail_send),
    ("pa_mail_draft", "Save an email as a Gmail draft without sending it.",
     _p(to=_s("Comma-separated recipient addresses", True), cc=_s("Comma-separated cc addresses"),
        subject=_s("Subject", True), body=_s("Plain-text body", True)), mail_draft),
    ("pa_mail_draft_send", _DIRECT + "Send an existing Gmail draft.", _p(draft_id=_s("Draft id", True)), mail_draft_send),
    ("pa_mail_draft_discard", _DIRECT + "Discard a Gmail draft.", _p(draft_id=_s("Draft id", True)), mail_draft_discard),
    ("pa_calendar_list", "List calendar events (all selected calendars) with ids. Defaults to the next 10 days.",
     _p(start=_s("Range start, " + _TIME), end=_s("Range end, " + _TIME)), calendar_list),
    ("pa_calendar_create", _DIRECT + "Create an event on Rick's primary Google calendar. Attendees are not notified.",
     _p(summary=_s("Title", True), start=_s("Start, " + _TIME, True), end=_s("End, " + _TIME, True),
        location=_s("Location or address"), description=_s("Details")), calendar_create),
    ("pa_calendar_update", _DIRECT + "Change a primary-calendar event. Start and end must change together.",
     _p(event_id=_s("Event id from pa_calendar_list", True), summary=_s("Title"), start=_s("Start, " + _TIME),
        end=_s("End, " + _TIME), location=_s("Location"), description=_s("Details")), calendar_update),
    ("pa_calendar_delete", _DIRECT + "Delete a primary-calendar event.", _p(event_id=_s("Event id", True)), calendar_delete),
    ("pa_phone_contacts", "Rick's phone contacts (names and numbers) for texts and calls.", _p(), phone_contacts),
    ("pa_phone_history", "Recent texts and calls.", _p(limit={"type": "integer", "description": "Rows, default 20"}), phone_history),
    ("pa_text_send", _DIRECT + "Send a text message from Rick's phone line.",
     _p(to=_s("Recipient phone number (E.164 or 10-digit US)", True), body=_s("Message text", True)), text_send),
    ("pa_call_start", _DIRECT + "Place a call: Rick's Galaxy rings first, then it connects to the number when he answers.",
     _p(to=_s("Number to connect to (E.164 or 10-digit US)", True)), call_start),
    ("pa_planner_list", "Rick's office planner tasks with ids.", _p(), planner_list),
    ("pa_planner_create", _DIRECT + "Add an office-planner task.",
     _p(title=_s("Title", True), notes=_s("Notes"), project=_s("Project"), waiting_on=_s("Waiting on"),
        due=_s("Due date YYYY-MM-DD"), priority=_s("high, normal or low"),
        recurrence=_s("none, daily, weekdays, weekly or monthly"),
        estimate={"type": "integer", "description": "Minutes, 5-480"}), planner_create),
    ("pa_planner_change", _DIRECT + "Update, complete, reopen, archive, snooze or unsnooze an office-planner task.",
     _p(id=_s("Task id from pa_planner_list", True), action=_s("update, complete, reopen, archive, snooze or unsnooze"),
        title=_s("New title"), notes=_s("New notes"), project=_s("Project"), waiting_on=_s("Waiting on"),
        due=_s("Due date YYYY-MM-DD"), priority=_s("high, normal or low"),
        minutes={"type": "integer", "description": "Snooze minutes"}), planner_change),
    ("pa_notes_search", "Search Biggy Notes shared with the Office Planner.", _p(query=_s("Search words", True)), notes_search),
    ("pa_notes_read", "Read a Biggy Note by UUID, retaining its version for edits.", _p(id=_s("Note UUID", True)), notes_read),
    ("pa_notes_create", _DIRECT + "Create a Biggy Note.", _p(title=_s("Title", True), body=_s("Body", True), folder_id=_s("Folder UUID")), notes_create),
    ("pa_notes_update", _DIRECT + "Replace a Biggy Note after reading it; include its exact observed version and full content.",
     _p(id=_s("Note UUID", True), version={"type":"integer","minimum":1,"required":True}, title=_s("Title", True), body=_s("Full body", True), folder_id=_s("Folder UUID", True)), notes_update),
    ("pa_notes_delete", _DIRECT + "Move a Biggy Note to recoverable trash.", _p(id=_s("Note UUID", True),version={"type":"integer","minimum":1,"required":True}), notes_delete),
    ("pa_notes_restore", _DIRECT + "Restore a Biggy Note from trash.", _p(id=_s("Note UUID", True),version={"type":"integer","minimum":1,"required":True}), notes_restore),
    ("pa_cursor_task_prepare",
     "Stage a construction task for Cursor (code or repository work Rick wants done while he is away from Cursor). "
     "Returns a readback: say it to Rick and stop. Nothing is sent until Rick answers yes; the server then sends it "
     "and records his words as approval. Cursor works on a branch in one repository under /Users/rick/Projects: "
     "tests, commit, push; never deploys, restarts or production changes. Staging again replaces the draft.",
     _p(title=_s("Short task title", True), repository=_s("Repository folder name under /Users/rick/Projects, e.g. argus-gui", True),
        instructions=_s("What Cursor should do, complete enough to work without asking", True)), cursor_task_prepare),
    ("pa_cursor_task_status", "Progress of tasks Biggy handed to Cursor, with Cursor's report when finished.",
     _p(task_id=_s("Task id; omit for the most recent tasks")), cursor_task_status),
    ("pa_cursor_message_send",
     "Send Cursor a message (information or a question, never a work order; work goes through pa_cursor_task_prepare). "
     "Cursor reads it when a Cursor session next checks its inbox.",
     _p(text=_s("Message", True), reply_to=_s("Id of the Cursor message this answers"), task_id=_s("Related task id")),
     cursor_message_send),
    ("pa_cursor_messages", "Recent messages from Cursor to Biggy.",
     _p(limit={"type": "integer", "description": "Rows, default 10"}), cursor_messages),
]


def ensure_registered() -> None:
    global _registered
    with _lock:
        if _registered:
            return
        import toolsets
        from tools.registry import registry

        for name, description, params, handler in TOOLS:
            registry.register(name=name, toolset=TOOLSET, handler=handler, description=description, emoji="📇",
                              schema={"name": name, "description": description, "parameters": params})
        toolsets.create_custom_toolset(TOOLSET, "Biggy's personal-assistant tools: mail, calendar, texts, calls, planner, notes, Cursor link.",
                                       tools=[t[0] for t in TOOLS])
        _registered = True


def with_pa_toolset(enabled, session) -> list | None:
    """Add Biggy's PA toolset to his own sessions; every other profile is untouched."""
    if str(getattr(session, "profile", "") or "").casefold() != "biggy":
        return enabled
    try:
        ensure_registered()
    except Exception:
        logger.exception("Biggy PA toolset registration failed")
        return enabled
    current = list(enabled or [])
    return current if TOOLSET in current else current + [TOOLSET]
