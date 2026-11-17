"""Progress of synchronous (pedal) agent turns, polled by the Biggy cockpit.

The sync chat path returns one JSON response at the end of the turn, so without
this the cockpit has nothing to show while the agent calls tools. State is
in-memory only and holds tool names, short argument previews and interim text.
"""
from __future__ import annotations

import json
import threading
import time

MAX_TOOLS = 12
PREVIEW_CHARS = 90
TEXT_CHARS = 1400
KEEP_DONE_S = 20

_LOCK = threading.Lock()
_RUNS: dict[str, dict] = {}


def _preview(args) -> str:
    if not isinstance(args, dict):
        return ""
    parts = []
    for key, value in args.items():
        if isinstance(value, (str, int, float)) and not isinstance(value, bool) and str(value).strip():
            parts.append(f"{key}: {' '.join(str(value).split())}")
        if len(parts) == 2:
            break
    return ", ".join(parts)[:PREVIEW_CHARS]


def _is_error(result) -> bool:
    try:
        data = json.loads(result) if isinstance(result, str) else result
    except (TypeError, ValueError):
        return False
    return isinstance(data, dict) and bool(data.get("error")) and not data.get("ok")


def start(sid: str) -> None:
    with _LOCK:
        _RUNS[sid] = {"started": time.time(), "ended": 0.0, "tools": [], "text": "", "governed_quick_ack": None}


def set_governed_quick_ack(sid: str, payload: dict) -> None:
    with _LOCK:
        run = _RUNS.get(sid)
        if not run:
            _RUNS[sid] = {
                "started": time.time(),
                "ended": 0.0,
                "tools": [],
                "text": "",
                "governed_quick_ack": None,
            }
            run = _RUNS[sid]
        run["governed_quick_ack"] = dict(payload) if isinstance(payload, dict) else None


def finish_governed_browser_ack_progress(sid: str, request_id: str) -> None:
    """End browser quick-ack sync progress for one outgoing request_id only."""
    session_key = str(sid or "").strip()
    rid = str(request_id or "").strip()
    if not session_key or not rid:
        return
    with _LOCK:
        run = _RUNS.get(session_key)
        if not run or run["ended"]:
            return
        ack = run.get("governed_quick_ack")
        if not isinstance(ack, dict):
            return
        if str(ack.get("request_id") or "").strip() != rid:
            return
        run["ended"] = time.time()


def finish(sid: str) -> None:
    with _LOCK:
        run = _RUNS.get(sid)
        if run and not run["ended"]:
            run["ended"] = time.time()


def tool_started(sid: str, call_id, name, args) -> None:
    with _LOCK:
        run = _RUNS.get(sid)
        if not run or run["ended"] or not name:
            return
        run["tools"].append({
            "id": str(call_id or ""), "name": str(name), "preview": _preview(args),
            "done": False, "is_error": False,
        })
        del run["tools"][:-MAX_TOOLS]


def tool_completed(sid: str, call_id, name, result) -> None:
    with _LOCK:
        run = _RUNS.get(sid)
        if not run or run["ended"]:
            return
        for tool in reversed(run["tools"]):
            if not tool["done"] and (tool["id"] == str(call_id or "") if call_id else tool["name"] == name):
                tool["done"] = True
                tool["is_error"] = _is_error(result)
                return


def interim_text(sid: str, text) -> None:
    with _LOCK:
        run = _RUNS.get(sid)
        if run and not run["ended"] and str(text or "").strip():
            run["text"] = str(text).strip()[-TEXT_CHARS:]


def snapshot(sid: str) -> dict:
    now = time.time()
    with _LOCK:
        for key in [k for k, r in _RUNS.items() if r["ended"] and now - r["ended"] > KEEP_DONE_S]:
            del _RUNS[key]
        run = _RUNS.get(sid)
        if not run:
            return {"active": False}
        ack = run.get("governed_quick_ack")
        return {
            "active": not run["ended"],
            "started": run["started"],
            "elapsed_s": round((run["ended"] or now) - run["started"]),
            "tools": [dict(t) for t in run["tools"]],
            "text": run["text"],
            "governed_quick_ack": dict(ack) if isinstance(ack, dict) else None,
        }


def attach(agent, sid: str) -> None:
    """Record this agent's tool activity under ``sid`` until ``finish``."""
    start(sid)
    agent.tool_start_callback = lambda call_id, name, args: tool_started(sid, call_id, name, args)
    agent.tool_complete_callback = (
        lambda call_id, name, args, result: tool_completed(sid, call_id, name, result)
    )
    agent.interim_assistant_callback = lambda text, **_kw: interim_text(sid, text)
