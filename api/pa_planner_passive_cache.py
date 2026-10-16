"""Bounded profile-local Planner read contract; stdlib only, SQLite mode=ro.

No Planner constructor, provider client, mkdir, DDL, writes or scheduling.
WAL sources are deliberately unavailable: mode=ro can create/update sidecars,
and immutable reads could silently omit live WAL transactions.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import sqlite3
import stat
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _gap(reason):
    return {"schema": "planner-passive-cache-v1", "observation_kind": "source",
            "source_observed_at": None, "revision": None, "complete": False,
            "collection_success": False, "rows": [], "gaps": [reason]}


def _safe_path(path):
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
        raise ValueError("invalid_path")
    for part in (path, *path.parents):
        try:
            if stat.S_ISLNK(part.lstat().st_mode):
                raise ValueError("symlink_path")
        except FileNotFoundError:
            continue


def _authorizer(action, arg1, arg2, dbname, trigger):
    if action == sqlite3.SQLITE_PRAGMA:
        return sqlite3.SQLITE_OK if arg1 == "table_info" and arg2 in ("tasks", "history") else sqlite3.SQLITE_DENY
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
               sqlite3.SQLITE_TRANSACTION}
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def _schema(db):
    required = {"tasks": [("id", "TEXT"), ("payload", "TEXT"), ("parent", "TEXT")],
                "history": [("seq", "INTEGER"), ("task_id", "TEXT"), ("at", "TEXT"), ("action", "TEXT")]}
    for table, columns in required.items():
        kind = db.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone()
        if kind != ("table",):
            return False
        actual = db.execute(f"PRAGMA table_info({table})").fetchall()
        if [(row[1], row[2].upper()) for row in actual] != columns:
            return False
        if actual[0][5] != 1 or (table == "tasks" and actual[1][3] != 1):
            return False
    return True


def _native_metadata(ident, profile_id, version, created, updated, source, waiting_on):
    if (not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ident)
            or not isinstance(profile_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile_id)):
        raise ValueError("native_identity_unqualified")
    if type(version) is not int or not 1 <= version <= 9007199254740991:
        raise ValueError("native_version_unqualified")
    for value in (created, updated):
        if not isinstance(value, str) or not value or len(value) > 80:
            raise ValueError("native_provenance_unqualified")
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("native_provenance_unqualified") from exc
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError("native_provenance_unqualified")
    if (not isinstance(source, str) or len(source) > 1000
            or not isinstance(waiting_on, str) or len(waiting_on) > 120):
        raise ValueError("native_provenance_unqualified")
    legacy = f"planner:{profile_id}:{ident}"
    return {"source_id": legacy, "legacy_source_id": legacy,
            "canonical_source_id": f"office_planner:{profile_id}:{ident}",
            "namespace": "office_planner", "profile": profile_id, "record_id": ident,
            "record_revision": version, "version": version, "created": created,
            "updated": updated, "source": source, "waiting_on": waiting_on}


def project_brief_planner_cache(cache, *, profile_id):
    """Data-only exact projection; keep legacy identity explicit and snapshot gaps.

    Saved snapshots are not passed here or retroactively enriched. Namespace
    mapping comes from the validated same raw Planner row, never title matching
    or a legacy source-ID prefix guess.
    """
    if not isinstance(cache, dict) or not isinstance(cache.get("rows"), list):
        raise ValueError("planner_cache_shape_invalid")
    if not isinstance(profile_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile_id):
        raise ValueError("native_identity_unqualified")
    frozen = copy.deepcopy(cache)
    if len(frozen["rows"]) > 200:
        raise ValueError("planner_projection_row_limit")
    gaps = frozen.get("gaps")
    if not isinstance(gaps, list) or len(gaps) > 200 or any(not isinstance(g, str) or len(g) > 120 for g in gaps):
        raise ValueError("planner_cache_gaps_invalid")
    result = []
    ids = set()
    for row in frozen["rows"]:
        try:
            if not isinstance(row, dict) or row.get("type") != "fact" or not isinstance(row.get("text"), str) or len(row["text"]) > 5000:
                raise ValueError("planner_projection_row_invalid")
            expected = _native_metadata(row.get("record_id"), profile_id, row.get("version"), row.get("created"),
                                        row.get("updated"), row.get("source"), row.get("waiting_on"))
            allowed = set(expected) | {"title", "status", "priority", "due", "timezone", "text", "type"}
            if set(row) != allowed:
                raise ValueError("planner_projection_row_invalid")
            _selected_fields(row["title"], row["status"], row["priority"], row["due"], row["timezone"])
            if row["source_id"] in ids:
                raise ValueError("duplicate_planner_identity")
            if any(type(row.get(key)) is not type(value) or row.get(key) != value for key, value in expected.items()):
                raise ValueError("native_identity_or_provenance_mismatch")
            projected = dict(row)
            del projected["type"]
            projected["kind"] = "fact"
            result.append(projected)
            ids.add(projected["source_id"])
        except ValueError as exc:
            gaps.append(str(exc))  # fixed adapter reason, not source text
    frozen["rows"] = result
    frozen["gaps"] = sorted(set(gaps))
    frozen["complete"] = frozen.get("complete") is True and not frozen["gaps"]
    return frozen


def _selected_fields(title, status, priority, due, zone):
    if not isinstance(title, str) or not title.strip() or len(title) > 240 or any(ord(c) < 32 for c in title):
        raise ValueError("invalid_selected_fields")
    if status not in ("open", "waiting", "done", "archived") or priority not in ("high", "normal", "low"):
        raise ValueError("invalid_selected_fields")
    if not isinstance(due, str) or len(due) > 10 or not isinstance(zone, str) or len(zone) > 80:
        raise ValueError("invalid_selected_fields")
    if due:
        try:
            if date.fromisoformat(due).isoformat() != due:
                raise ValueError("invalid date")
        except ValueError as exc:
            raise ValueError("unqualified_due_date") from exc
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("unqualified_timezone") from exc
    return {"title": title, "status": status, "priority": priority, "due": due, "timezone": zone}


def _row(raw, profile_id):
    (ident, valid_json, object_json, payload_size, payload_id, title, status, priority, due, zone,
     version, created, updated, source, waiting_on, version_type, created_type, updated_type, source_type, waiting_type) = raw
    if (not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ident)
            or valid_json != 1 or object_json != "object" or payload_size > 32_768 or payload_id != ident):
        raise ValueError("malformed_or_oversized_row")
    fields = _selected_fields(title, status, priority, due, zone)
    if version_type != "integer":
        raise ValueError("native_version_unqualified")
    if any(kind != "text" for kind in (created_type, updated_type, source_type, waiting_type)):
        raise ValueError("native_provenance_unqualified")
    metadata = _native_metadata(ident, profile_id, version, created, updated, source, waiting_on)
    return {"type": "fact", **fields, **metadata,
            "text": (f"{title} | status={status} | priority={priority} | due={due or 'unspecified'} | timezone={zone}"
                     f" | canonical_source_id={metadata['canonical_source_id']} | native_version={version} | updated={updated}"
                     f" | source={source or 'unspecified'} | waiting_on={waiting_on or 'unspecified'}")}


def read_passive_cache(database: Path, *, profile_root: Path, state_root: Path,
                       profile_id: str, qualified: bool, row_limit: int = 100,
                       max_database_bytes: int = 16_777_216, clock=None) -> dict:
    """Read only an already server-qualified profile's exact Planner database.

    profile_root/state_root are explicit server context, never environment/default
    guesses. Read time observes the local authoritative SQLite snapshot itself,
    unlike a timestamp observing a HAL collector's copy. No overdue inference.
    """
    if qualified is not True:
        return _gap("profile_context_unqualified")
    if (not isinstance(profile_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile_id)
            or type(row_limit) is not int or not 1 <= row_limit <= 200
            or type(max_database_bytes) is not int or not 100 <= max_database_bytes <= 67_108_864):
        return _gap("invalid_bounds_or_profile")
    try:
        for path in (profile_root, state_root, database):
            _safe_path(path)
        if state_root != profile_root / "webui-state" or database != state_root / "office-planner" / "tasks.sqlite":
            return _gap("outside_qualified_profile")
        info = database.stat()
        if not stat.S_ISREG(info.st_mode):
            return _gap("not_regular_database")
        if info.st_size > max_database_bytes:
            return _gap("database_size_limit")
        # No WAL/SHM creation or untrustworthy immutable reading. Header check
        # is bounded and never reads owner task payloads outside selected SQL.
        with database.open("rb") as handle:
            header = handle.read(100)
        if len(header) < 100 or header[:16] != b"SQLite format 3\x00":
            return _gap("invalid_database_header")
        if header[18:20] != b"\x01\x01":
            return _gap("wal_or_unknown_journal_requires_qualified_snapshot")
        uri = database.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.set_authorizer(_authorizer)
            db.execute("BEGIN")
            if not _schema(db):
                return _gap("unknown_schema")
            # Selected task fields and native provenance cross this read-only
            # boundary as data. Private notes/history are never projected, and
            # provenance URLs/text are never dereferenced or treated as authority.
            fields = ("id", "title", "status", "priority", "due", "timezone", "version", "created", "updated", "source", "waiting_on")
            expressions = ",".join(f"CASE WHEN json_valid(payload) AND length(CAST(payload AS BLOB))<=32768 "
                f"THEN json_extract(payload,'$.{field}') END" for field in fields)
            native_types = ",".join(f"CASE WHEN json_valid(payload) AND length(CAST(payload AS BLOB))<=32768 "
                f"THEN json_type(payload,'$.{field}') END" for field in ("version", "created", "updated", "source", "waiting_on"))
            query = ("SELECT id,json_valid(payload),CASE WHEN json_valid(payload) THEN json_type(payload) END,"
                     "length(CAST(payload AS BLOB))," + expressions
                     + "," + native_types
                     + " FROM tasks ORDER BY id LIMIT ?")
            raw = db.execute(query, (row_limit + 1,)).fetchall()
            observed = (clock or (lambda: datetime.now(timezone.utc)))()
            if not isinstance(observed, datetime) or observed.tzinfo is None or observed.utcoffset() is None:
                return _gap("invalid_observation_clock")
            observed = observed.astimezone(timezone.utc).isoformat()
            rows, gaps = [], []
            if len(raw) > row_limit:
                gaps.append("row_limit")
            for record in raw[:row_limit]:
                try:
                    rows.append(_row(record, profile_id))
                except ValueError as exc:
                    gaps.append(str(exc))  # fixed reason only; never source data
            after = database.stat()
            if (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
                return _gap("database_identity_changed")
        revision = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return {"schema": "planner-passive-cache-v1", "observation_kind": "source",
                "source_observed_at": observed, "revision": revision, "complete": not gaps,
                "collection_success": True, "rows": rows, "gaps": sorted(set(gaps))}
    except FileNotFoundError:
        return _gap("database_missing")
    except PermissionError:
        return _gap("database_permission_denied")
    except ValueError as exc:
        return _gap(str(exc))
    except (OSError, sqlite3.Error):
        return _gap("database_read_unavailable")
