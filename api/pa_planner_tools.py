"""Bounded correlation handles for Hermes; handles confer no authorization."""

import copy
import threading
import time
import uuid

from api import pa_planner_writes as planner

_LOCK = threading.Lock()
_CONTEXTS = {}
MAX_CONTEXTS = 128
TTL_SECONDS = 300


def context(task_id=None):
    current = planner.context(task_id)
    handle = uuid.uuid4().hex
    with _LOCK:
        now = time.monotonic()
        for key in list(_CONTEXTS):
            if _CONTEXTS[key]["expires"] <= now:
                del _CONTEXTS[key]
        if len(_CONTEXTS) >= MAX_CONTEXTS:
            raise ValueError(
                "Too many pending Planner contexts; check existing operations first"
            )
        _CONTEXTS[handle] = {
            "expected": copy.deepcopy(current["expected"]),
            "operation_id": str(uuid.uuid4()),
            "expires": now + TTL_SECONDS,
            "request": None,
        }
    return {
        **current,
        "context_id": handle,
        "note": "Use this context once for one requested operation. Reuse it to check an uncertain result; never create a replacement operation automatically.",
    }


def _get(context_id):
    if not isinstance(context_id, str):
        raise ValueError("Read a Planner context first")
    with _LOCK:
        current = _CONTEXTS.get(context_id)
        if current is None or current["expires"] <= time.monotonic():
            raise ValueError(
                "Planner context expired or server restarted. Check the saved task/operation; do not recreate an uncertain task."
            )
        return current


def write(args, action):
    selected = _get(args.get("context_id"))
    fields = args.get("fields")
    if not isinstance(fields, dict) or set(fields) - planner.FIELDS:
        raise ValueError("Supported requested Planner fields required")
    if action == "create":
        fields = {key: value for key, value in fields.items() if value is not None}
        for key in ("status", "priority", "timezone"):
            if fields.get(key) == "":
                fields.pop(key)
    elif action in ("complete", "reopen"):
        if args.get("changed_fields"):
            raise ValueError("Complete/reopen does not edit other task fields")
        fields = {}
    else:
        changed = args.get("changed_fields")
        if (
            not isinstance(changed, list)
            or not changed
            or len(changed) != len(set(changed))
            or any(key not in planner.FIELDS for key in changed)
        ):
            raise ValueError("List only fields the operator requested changing")
        fields = {key: fields.get(key) for key in changed}
        for key in ("due", "waiting_on", "notes", "project"):
            if key in fields and fields[key] is None:
                fields[key] = ""
    payload = {
        "schema": planner.SCHEMA,
        "operation_id": selected["operation_id"],
        "expected": selected["expected"],
        "action": action,
        "fields": fields,
        "mode": "save",
    }
    planner._request(payload)
    with _LOCK:
        previous = selected["request"]
        if previous is not None and planner.digest(previous) != planner.digest(payload):
            raise ValueError(
                "This context is already bound to different task content; check its original result"
            )
        selected["request"] = copy.deepcopy(payload)
    return planner.action(payload)


def check(context_id):
    selected = _get(context_id)
    if selected["request"] is None:
        return {
            "ok": False,
            "state": "not_submitted",
            "operation_id": selected["operation_id"],
        }
    return planner.action({**selected["request"], "mode": "check"})
