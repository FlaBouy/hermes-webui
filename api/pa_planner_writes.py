"""Bounded atomic writes to the existing profile-local Office Planner database."""

from __future__ import annotations
import copy
import hashlib
import json
import os
import re
import sqlite3
import stat
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from api import office_planner as office

SCHEMA = "biggy-planner-write-v1"
TABLE = "planner_write_operations"
FIELDS = frozenset(
    {"title", "notes", "project", "due", "timezone", "priority", "waiting_on", "status"}
)
STATES = {
    "create": "created",
    "update": "updated",
    "complete": "completed",
    "reopen": "reopened",
}


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


def _profile():
    from api.profiles import get_active_hermes_home, get_active_profile_name
    from api.pa_planner_passive_cache import _safe_path

    if get_active_profile_name() != "biggy":
        raise PermissionError("Biggy Planner profile required")
    home = Path(get_active_hermes_home()).resolve()
    planner = office.store()
    path = planner.path.absolute()
    _safe_path(path)
    if path != home / "webui-state/office-planner/tasks.sqlite":
        raise PermissionError("Planner store is not bound to the active Biggy profile")
    return (
        planner,
        path,
        hashlib.sha256(
            json.dumps([str(home), str(path)], separators=(",", ":")).encode()
        ).hexdigest(),
    )


def _identity(path):
    record_id = office._daily_identity(path)
    if record_id != "absent" and stat.S_IMODE(path.stat().st_mode) & 0o022:
        raise PermissionError("Planner store permissions are unsafe")
    return record_id


def _bound(path, binding_id, store_identity, authority_check=None):
    _, current, current_binding = _profile()
    if (
        current != path
        or current_binding != binding_id
        or _identity(path) != store_identity
    ):
        raise office.Conflict("Planner profile or store changed; read it again")
    if authority_check is not None:
        authority_check()


def _read(path):
    connection = office._daily_read_connection(path)

    def allow(action, arg1, arg2, dbname, trigger):
        if action == sqlite3.SQLITE_PRAGMA:
            return (
                sqlite3.SQLITE_OK
                if arg1 == "table_info"
                and arg2
                in (
                    "tasks",
                    "history",
                    "daily_office_operations",
                    TABLE,
                    "planner_source_items",
                )
                else sqlite3.SQLITE_DENY
            )
        return (
            sqlite3.SQLITE_OK
            if action
            in (
                sqlite3.SQLITE_SELECT,
                sqlite3.SQLITE_READ,
                sqlite3.SQLITE_FUNCTION,
                sqlite3.SQLITE_TRANSACTION,
            )
            else sqlite3.SQLITE_DENY
        )

    connection.set_authorizer(allow)
    return connection


def _rows(path):
    with closing(_read(path)) as connection:
        rows = connection.execute(
            "SELECT id,payload FROM tasks ORDER BY id LIMIT 5001"
        ).fetchall()
    if len(rows) > 5000:
        raise ValueError("Planner source limit reached")
    result = []
    for record_id, payload in rows:
        row = office._daily_task_row(json.loads(payload))
        if row["id"] != record_id:
            raise ValueError("Planner task identity mismatch")
        result.append(row)
    return result


def context(task_id=None):
    _, path, binding_id = _profile()
    store_identity = _identity(path)
    rows = _rows(path) if store_identity != "absent" else []
    expected = {"binding_id": binding_id, "store_identity": store_identity}
    task = None
    if task_id is not None:
        if not isinstance(task_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,128}", task_id
        ):
            raise ValueError("Exact task ID required")
        matches = [row for row in rows if row["id"] == task_id]
        if len(matches) != 1:
            raise ValueError("Planner task not found")
        task = matches[0]
        expected.update(task_id=task_id, version=task["version"])
    _bound(path, binding_id, store_identity)
    return {
        "schema": "biggy.planner.write-context.v1",
        "ok": True,
        "expected": expected,
        "timezone": "America/Chicago",
        "task": task,
    }


def listing(query=""):
    if not isinstance(query, str) or len(query) > 240:
        raise ValueError("Bounded Planner title query required")
    _, path, binding_id = _profile()
    store_identity = _identity(path)
    rows = _rows(path) if store_identity != "absent" else []
    if query:
        rows = [row for row in rows if query.casefold() in row["title"].casefold()]
    _bound(path, binding_id, store_identity)
    keep = (
        "id",
        "version",
        "title",
        "status",
        "priority",
        "due",
        "timezone",
        "waiting_on",
        "recurrence",
        "project",
    )
    return {
        "schema": "biggy.planner.list.v1",
        "ok": True,
        "expected": {"binding_id": binding_id, "store_identity": store_identity},
        "timezone": "America/Chicago",
        "tasks": [{k: row[k] for k in keep if k in row} for row in rows[:100]],
        "coverage": {
            "complete": len(rows) <= 100,
            "truncated": len(rows) > 100,
            "total_matching": len(rows),
        },
    }


def _request(payload):
    if (
        not isinstance(payload, dict)
        or set(payload)
        != {"schema", "operation_id", "expected", "action", "fields", "mode"}
        or payload["schema"] != SCHEMA
        or payload["action"] not in STATES
        or payload["mode"] not in ("save", "check")
    ):
        raise ValueError("Exact bound Planner write request required")
    try:
        operation_id = str(uuid.UUID(payload["operation_id"]))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Canonical Planner operation UUID required") from None
    if operation_id != payload["operation_id"]:
        raise ValueError("Canonical Planner operation UUID required")
    expected = payload["expected"]
    keys = {"binding_id", "store_identity"} | (
        {"task_id", "version"} if payload["action"] != "create" else set()
    )
    if not isinstance(expected, dict) or set(expected) != keys:
        raise ValueError("Exact Planner context required")
    if any(
        not isinstance(expected[k], str) or not 0 < len(expected[k]) <= 128
        for k in keys - {"version"}
    ):
        raise ValueError("Planner identity required")
    if "version" in keys and (
        type(expected["version"]) is not int or expected["version"] < 1
    ):
        raise ValueError("Exact current task version required")
    fields = payload["fields"]
    if not isinstance(fields, dict) or set(fields) - FIELDS:
        raise ValueError(
            "Unsupported Planner fields; no source authority may be supplied"
        )
    if payload["action"] in ("complete", "reopen") and fields:
        raise ValueError("Complete/reopen requires empty fields")
    if payload["action"] == "update" and not fields:
        raise ValueError("At least one requested task field required")
    # Validate before opening any writer. Merging with the exact current row follows in transaction.
    for key, value in fields.items():
        if not isinstance(value, str):
            raise ValueError("Planner fields must be strings")
    if (
        "due" in fields
        and fields["due"]
        and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fields["due"])
    ):
        raise ValueError("Planner due dates are YYYY-MM-DD only, not appointment times")
    if payload["action"] == "create":
        office.clean(fields)
    else:
        probe = {"title": "validation", **fields}
        office.clean(probe)
    return (
        operation_id,
        expected,
        fields,
        digest({k: v for k, v in payload.items() if k != "mode"}),
    )


def _operation_schema(connection, create=False):
    row = connection.execute(
        "SELECT type FROM sqlite_master WHERE name=?", (TABLE,)
    ).fetchone()
    if row is None:
        if create:
            connection.execute(
                "CREATE TABLE planner_write_operations(operation_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,store_identity TEXT NOT NULL,receipt TEXT NOT NULL)"
            )
        return
    columns = [
        (row[1], row[2].upper(), row[5])
        for row in connection.execute("PRAGMA table_info(planner_write_operations)")
    ]
    if row != ("table",) or columns != [
        ("operation_id", "TEXT", 1),
        ("payload_hash", "TEXT", 0),
        ("store_identity", "TEXT", 0),
        ("receipt", "TEXT", 0),
    ]:
        raise ValueError("Planner operation ledger schema unavailable")


def _retained(connection, operation_id, payload_hash, store_identity, binding_id):
    _operation_schema(connection)
    if not connection.execute(
        "SELECT 1 FROM sqlite_master WHERE name=?", (TABLE,)
    ).fetchone():
        return None
    found = connection.execute(
        "SELECT payload_hash,store_identity,receipt FROM planner_write_operations WHERE operation_id=?",
        (operation_id,),
    ).fetchone()
    if found is None:
        return None
    if found[:2] != (payload_hash, store_identity):
        raise office.Conflict(
            "Planner operation was used for different content or store; nothing was changed"
        )
    receipt = json.loads(found[2])
    if (
        receipt.get("schema") != "biggy.planner.write-receipt.v1"
        or receipt.get("operation_id") != operation_id
        or receipt.get("payload_hash") != payload_hash
        or receipt.get("binding_id") != binding_id
    ):
        raise office.Conflict("Planner operation receipt could not be verified")
    return receipt


def _replay(connection, receipt):
    if receipt["state"] == "reserved":
        return None
    found = connection.execute(
        "SELECT payload FROM tasks WHERE id=?", (receipt["task"]["id"],)
    ).fetchone()
    if not found:
        raise office.Conflict(
            "Previously committed task is unavailable; no replacement created"
        )
    task = office._daily_task_row(json.loads(found[0]))
    return {
        **receipt,
        "task": task,
        "replayed": True,
        "committed_version": receipt.get(
            "committed_version", receipt["task"]["version"]
        ),
        "message": "The original operation was already committed; current task shown. Nothing was changed.",
    }


def _safe_connection(path):
    from api.pa_planner_passive_cache import _schema

    connection = sqlite3.connect(path, timeout=10)
    try:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("BEGIN IMMEDIATE")
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        if tables and not _schema(connection):
            raise ValueError("Planner task schema unavailable")
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='trigger'"
        ).fetchone():
            raise ValueError("Unexpected Planner triggers")
        if not tables:
            connection.execute(
                "CREATE TABLE tasks (id TEXT PRIMARY KEY,payload TEXT NOT NULL,parent TEXT UNIQUE)"
            )
            connection.execute(
                "CREATE TABLE history(seq INTEGER PRIMARY KEY,task_id TEXT,at TEXT,action TEXT)"
            )
        _operation_schema(connection, True)
        return connection
    except Exception:
        connection.close()
        raise


def action(payload, *, authority_check=None, now=None, _review=None):
    operation_id, expected, fields, payload_hash = _request(payload)
    if _review is not None:
        payload_hash = digest(
            {
                "planner": {k: v for k, v in payload.items() if k != "mode"},
                "review_source": _review,
            }
        )
    planner, path, binding_id = _profile()
    initial_store_identity = _identity(path)
    if expected["binding_id"] != binding_id:
        raise office.Conflict("Planner profile changed")
    if authority_check is not None:
        authority_check()
    # Read-only check never initializes or alters the store.
    if payload["mode"] == "check":
        if initial_store_identity == "absent":
            if expected["store_identity"] != "absent":
                raise office.Conflict(
                    "Original Planner store is unavailable; do not retry in another store"
                )
            return {
                "schema": "biggy.planner.write-receipt.v1",
                "ok": False,
                "state": "not_found",
                "operation_id": operation_id,
                "effect_started": False,
            }
        with closing(_read(path)) as connection:
            receipt = _retained(
                connection,
                operation_id,
                payload_hash,
                initial_store_identity,
                binding_id,
            )
            result = _replay(connection, receipt) if receipt else None
            if not receipt and expected["store_identity"] != initial_store_identity:
                raise office.Conflict(
                    "Planner store changed; original operation cannot be checked here"
                )
        _bound(path, binding_id, initial_store_identity, authority_check)
        return result or {
            "schema": "biggy.planner.write-receipt.v1",
            "ok": False,
            "state": "not_found",
            "operation_id": operation_id,
            "effect_started": False,
        }
    if initial_store_identity != "absent":
        with closing(_read(path)) as connection:
            receipt = _retained(
                connection,
                operation_id,
                payload_hash,
                initial_store_identity,
                binding_id,
            )
            if receipt and receipt["state"] != "reserved":
                result = _replay(connection, receipt)
                _bound(path, binding_id, initial_store_identity, authority_check)
                return result
        if expected["store_identity"] != initial_store_identity and not receipt:
            raise office.Conflict("Planner store changed; read its context again")
    elif expected["store_identity"] != "absent" or payload["action"] != "create":
        raise office.Conflict("Planner store changed or task unavailable")
    _bound(path, binding_id, initial_store_identity, authority_check)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(_safe_connection(path)) as connection:
        commit_started = False
        try:
            store_identity = _identity(path)
            if (
                initial_store_identity != "absent"
                and store_identity != initial_store_identity
            ):
                raise office.Conflict("Planner store replaced")
            receipt = _retained(
                connection, operation_id, payload_hash, store_identity, binding_id
            )
            if receipt and receipt["state"] != "reserved":
                _bound(path, binding_id, store_identity, authority_check)
                return _replay(connection, receipt)
            if (
                expected["store_identity"] not in (store_identity, "absent")
                and not receipt
            ):
                raise office.Conflict("Planner store identity mismatch")
            if (
                expected["store_identity"] == "absent"
                and initial_store_identity != "absent"
                and not receipt
            ):
                raise office.Conflict(
                    "Store initialized by another operation; refresh first"
                )
            # First-store reservation survives a crash; task+final receipt still commit together.
            if initial_store_identity == "absent" and receipt is None:
                reserved = {
                    "schema": "biggy.planner.write-receipt.v1",
                    "state": "reserved",
                    "operation_id": operation_id,
                    "payload_hash": payload_hash,
                    "binding_id": binding_id,
                    "store_identity": store_identity,
                }
                connection.execute(
                    "INSERT INTO planner_write_operations VALUES (?,?,?,?)",
                    (operation_id, payload_hash, store_identity, json.dumps(reserved)),
                )
                _bound(path, binding_id, store_identity, authority_check)
                connection.commit()
                connection.execute("BEGIN IMMEDIATE")
            old = None
            request = {"action": payload["action"]}
            if payload["action"] != "create":
                found = connection.execute(
                    "SELECT payload FROM tasks WHERE id=?", (expected["task_id"],)
                ).fetchone()
                if not found:
                    raise ValueError("Planner task not found")
                old = office._daily_task_row(json.loads(found[0]))
                if old["version"] != expected["version"]:
                    raise office.Conflict("Task changed; read the current version")
                if old["recurrence"] != "none":
                    raise ValueError(
                        "Use the existing recurring-task interface; this bounded action is for single tasks"
                    )
                request.update(id=old["id"], version=old["version"])
            if payload["action"] in ("create", "update"):
                request["task"] = {**(old or {}), **fields}
            linked = None
            if _review is not None:
                _source_schema(connection, True)
                found = connection.execute(
                    "SELECT payload_hash,task_id,committed_version FROM planner_source_items WHERE project_id=? AND item_id=?",
                    (_review["review_project_id"], _review["source_item_id"]),
                ).fetchone()
                if found:
                    if found[0] != _review["source_hash"]:
                        raise office.Conflict(
                            "This review source item was already filed with different content; use an explicit versioned task edit"
                        )
                    existing = connection.execute(
                        "SELECT payload FROM tasks WHERE id=?", (found[1],)
                    ).fetchone()
                    if not existing:
                        raise office.Conflict(
                            "Previously filed task is missing; no replacement created"
                        )
                    linked = office._daily_task_row(json.loads(existing[0]))
                    linked_version = found[2]
                else:
                    request["task"] = {
                        **request["task"],
                        "review_project_id": _review["review_project_id"],
                        "source": "Project Review "
                        + _review["review_project_id"]
                        + " / "
                        + _review["source_item_id"],
                    }

            _bound(path, binding_id, store_identity, authority_check)
            result = (
                {"task": linked}
                if linked is not None
                else planner._act_in_transaction(connection, request, now)
            )
            task = office._daily_task_row(result["task"])
            if _review is not None and linked is None:
                connection.execute(
                    "INSERT INTO planner_source_items(project_id,item_id,payload_hash,task_id,committed_version) VALUES (?,?,?,?,?)",
                    (
                        _review["review_project_id"],
                        _review["source_item_id"],
                        _review["source_hash"],
                        task["id"],
                        task["version"],
                    ),
                )
                # Preserve any existing additive metadata unknown to the legacy normalizer.
            if old and payload["action"] == "update":
                known = set(office.clean(old)) | {
                    "id",
                    "created",
                    "updated",
                    "version",
                    "snoozed_until",
                    "recurrence_day",
                    "completed",
                }
                task.update({k: v for k, v in old.items() if k not in known})
                connection.execute(
                    "UPDATE tasks SET payload=? WHERE id=?",
                    (json.dumps(task), task["id"]),
                )
            receipt = {
                "schema": "biggy.planner.write-receipt.v1",
                "ok": True,
                "state": STATES[payload["action"]],
                "operation_id": operation_id,
                "payload_hash": payload_hash,
                "binding_id": binding_id,
                "store_identity": store_identity,
                "task": task,
                "replayed": False,
                "committed_version": task["version"],
            }
            if _review is not None:
                receipt.update(
                    source_existing=linked is not None,
                    source_link={
                        k: _review[k]
                        for k in (
                            "review_project_id",
                            "source_item_id",
                            "source_revision",
                        )
                    },
                    committed_version=linked_version
                    if linked is not None
                    else task["version"],
                )
            connection.execute(
                "INSERT OR REPLACE INTO planner_write_operations VALUES (?,?,?,?)",
                (operation_id, payload_hash, store_identity, json.dumps(receipt)),
            )
            _bound(path, binding_id, store_identity, authority_check)
            commit_started = True
            connection.commit()
            readback = connection.execute(
                "SELECT payload FROM tasks WHERE id=?", (task["id"],)
            ).fetchone()
            if not readback or json.loads(readback[0]) != task:
                raise RuntimeError("Committed Planner task readback differs")
            _bound(path, binding_id, store_identity, authority_check)
            return receipt
        except Exception:
            connection.rollback()
            if commit_started:
                return {
                    "schema": "biggy.planner.write-receipt.v1",
                    "ok": False,
                    "state": "unknown",
                    "operation_id": operation_id,
                    "binding_id": binding_id,
                    "store_identity": store_identity,
                    "error": "Planner commit/readback is uncertain. Check this exact operation; never repeat with a new operation ID.",
                }
            raise


def _source_schema(connection, create=False):
    found = connection.execute(
        "SELECT type FROM sqlite_master WHERE name='planner_source_items'"
    ).fetchone()
    if found is None:
        if create:
            connection.execute(
                "CREATE TABLE planner_source_items(project_id TEXT NOT NULL,item_id TEXT NOT NULL,payload_hash TEXT NOT NULL,task_id TEXT NOT NULL,committed_version INTEGER NOT NULL,PRIMARY KEY(project_id,item_id))"
            )
        return
    actual = [
        (row[1], row[2].upper(), row[5])
        for row in connection.execute("PRAGMA table_info(planner_source_items)")
    ]
    if found != ("table",) or actual != [
        ("project_id", "TEXT", 1),
        ("item_id", "TEXT", 2),
        ("payload_hash", "TEXT", 0),
        ("task_id", "TEXT", 0),
        ("committed_version", "INTEGER", 0),
    ]:
        raise ValueError("Review filing provenance schema unavailable")


def _review_request(payload):
    if (
        not isinstance(payload, dict)
        or set(payload)
        != {"schema", "operation_id", "expected", "fields", "mode", "source"}
        or payload["schema"] != "biggy-review-planner-file-v1"
    ):
        raise ValueError("Exact Project Reviews filing request required")
    source = payload["source"]
    if not isinstance(source, dict) or set(source) != {
        "review_project_id",
        "source_item_id",
        "source_revision",
    }:
        raise ValueError("Stable review source identity required")
    if not isinstance(source["review_project_id"], str) or not re.fullmatch(
        "[A-Za-z0-9_-]{1,128}", source["review_project_id"]
    ):
        raise ValueError("Stable project review ID required")
    if any(
        not isinstance(source[k], str)
        or not 0 < len(source[k]) <= 128
        or any(ord(c) < 33 or ord(c) == 127 for c in source[k])
        for k in ("source_item_id", "source_revision")
    ):
        raise ValueError("Stable review item/revision required")
    base = {
        **{k: v for k, v in payload.items() if k != "source"},
        "schema": SCHEMA,
        "action": "create",
    }
    _request(base)
    return base, {
        **source,
        "source_hash": digest(
            {"source": source, "task": office.clean(payload["fields"])}
        ),
    }


def file_review_task(payload, *, authority):
    """Server-side only. Caller retains the JSON operation and obtains fresh source authority on retry."""
    from api.pa_planner_review_authority import check

    check(authority, payload)
    base, source = _review_request(payload)
    return action(
        base, authority_check=lambda: check(authority, payload), _review=source
    )
