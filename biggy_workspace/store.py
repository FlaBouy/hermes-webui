"""Task/project/job persistence with optimistic revisions and transactional activity."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from biggy_workspace.freshness import classify_freshness


JOB_STATES = frozenset({"queued", "active", "blocked", "completed", "failed"})
JOB_TYPES = frozenset({"offline_echo", "ai_inference"})


class ConflictError(Exception):
    """Stale revision — no mutation and no success activity."""


class NotFoundError(Exception):
    pass


class ValidationError(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _iso_after(seconds: int) -> str:
    stamp = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=seconds)
    return stamp.isoformat().replace("+00:00", "Z")


def _row_to_project(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "status": row["status"],
        "notes": row["notes"],
        "revision": row["revision"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
        "provenance": row["provenance"],
    }


def _row_to_task(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "title": row["title"],
        "status": row["status"],
        "priority": row["priority"],
        "due_on": row["due_on"],
        "scheduled_start": row["scheduled_start"] if "scheduled_start" in keys else None,
        "scheduled_end": row["scheduled_end"] if "scheduled_end" in keys else None,
        "all_day": bool(row["all_day"]) if "all_day" in keys else False,
        "notes": row["notes"],
        "revision": row["revision"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
        "provenance": row["provenance"],
        "source_key": row["source_key"] if "source_key" in keys else None,
    }


def _row_to_focus(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "task_id": row["task_id"],
        "task_title": row["task_title"],
        "state": row["state"],
        "duration_seconds": int(row["duration_seconds"]),
        "remaining_seconds": int(row["remaining_seconds"]),
        "started_at": row["started_at"],
        "updated_at": row["updated_at"],
        "ended_at": row["ended_at"],
        "snooze_until": row["snooze_until"],
    }


def _row_to_job(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "type": row["type"],
        "state": row["state"],
        "idempotency_key": row["idempotency_key"],
        "payload": json.loads(row["payload_json"] or "{}"),
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "lease_until": row["lease_until"],
        "worker_id": row["worker_id"],
        "attempts": row["attempts"],
        "max_attempts": row["max_attempts"],
        "last_error": row["last_error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "completed_at": row["completed_at"],
    }


def _append_activity(
    conn: sqlite3.Connection,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    actor: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    at: str,
) -> None:
    conn.execute(
        "INSERT INTO activity(entity_type, entity_id, at, actor, action, before_json, after_json) "
        "VALUES (?,?,?,?,?,?,?)",
        (
            entity_type,
            entity_id,
            at,
            actor,
            action,
            json.dumps(before) if before is not None else None,
            json.dumps(after) if after is not None else None,
        ),
    )


class WorkspaceStore:
    def __init__(self, conn: sqlite3.Connection, *, actor: str = "local-dev"):
        self.conn = conn
        self.actor = actor

    def list_projects(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM projects WHERE deleted_at IS NULL ORDER BY name COLLATE NOCASE"
        ).fetchall()
        return [_row_to_project(r) for r in rows]

    def list_tasks(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM tasks WHERE deleted_at IS NULL "
            "ORDER BY scheduled_start IS NULL, scheduled_start, due_on IS NULL, due_on, title COLLATE NOCASE"
        ).fetchall()
        return [_row_to_task(r) for r in rows]

    def get_task(self, task_id: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL", (task_id,)
        ).fetchone()
        if not row:
            raise NotFoundError("Task not found")
        return _row_to_task(row)

    def create_focus_session(
        self,
        *,
        task_id: str,
        duration_seconds: int,
        task_title: str = "",
    ) -> dict[str, Any]:
        self.get_task(task_id)
        stamp = _now()
        ident = f"focus_{uuid.uuid4().hex}"
        session = {
            "id": ident,
            "task_id": task_id,
            "task_title": (task_title or "")[:240],
            "state": "active",
            "duration_seconds": duration_seconds,
            "remaining_seconds": duration_seconds,
            "started_at": stamp,
            "updated_at": stamp,
            "ended_at": None,
            "snooze_until": None,
        }
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "INSERT INTO focus_sessions("
                "id, task_id, task_title, state, duration_seconds, remaining_seconds, "
                "started_at, updated_at, ended_at, snooze_until) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    session["id"],
                    session["task_id"],
                    session["task_title"],
                    session["state"],
                    session["duration_seconds"],
                    session["remaining_seconds"],
                    session["started_at"],
                    session["updated_at"],
                    None,
                    None,
                ),
            )
            _append_activity(
                self.conn,
                entity_type="focus_session",
                entity_id=ident,
                action="focus_start",
                actor=self.actor,
                before=None,
                after={
                    "task_id": task_id,
                    "task_title": session["task_title"],
                    "duration_seconds": duration_seconds,
                    "state": "active",
                },
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return session

    def get_focus_session(self, session_id: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT * FROM focus_sessions WHERE id=?", (session_id,)
        ).fetchone()
        if not row:
            raise NotFoundError("Focus session not found")
        return _row_to_focus(row)

    def update_focus_session(self, session_id: str, **fields: Any) -> dict[str, Any]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM focus_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not row:
                raise NotFoundError("Focus session not found")
            before = _row_to_focus(row)
            after = dict(before)
            if "state" in fields and fields["state"] is not None:
                after["state"] = fields["state"]
            if "remaining_seconds" in fields and fields["remaining_seconds"] is not None:
                after["remaining_seconds"] = int(fields["remaining_seconds"])
            if "snooze_until" in fields:
                after["snooze_until"] = fields["snooze_until"]
            after["updated_at"] = _now()
            self.conn.execute(
                "UPDATE focus_sessions SET state=?, remaining_seconds=?, snooze_until=?, "
                "updated_at=? WHERE id=?",
                (
                    after["state"],
                    after["remaining_seconds"],
                    after["snooze_until"],
                    after["updated_at"],
                    session_id,
                ),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return after

    def complete_focus_session(self, session_id: str, *, reason: str) -> dict[str, Any]:
        if reason not in {"completed", "stopped"}:
            raise ValidationError("Invalid focus completion reason")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM focus_sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not row:
                raise NotFoundError("Focus session not found")
            before = _row_to_focus(row)
            stamp = _now()
            after = {
                **before,
                "state": reason,
                "ended_at": stamp,
                "updated_at": stamp,
                "snooze_until": None,
            }
            if reason == "completed":
                after["remaining_seconds"] = 0
            self.conn.execute(
                "UPDATE focus_sessions SET state=?, remaining_seconds=?, ended_at=?, "
                "updated_at=?, snooze_until=NULL WHERE id=?",
                (
                    after["state"],
                    after["remaining_seconds"],
                    after["ended_at"],
                    after["updated_at"],
                    session_id,
                ),
            )
            summary = {
                "task_id": after["task_id"],
                "task_title": after["task_title"],
                "duration_seconds": after["duration_seconds"],
                "remaining_seconds": after["remaining_seconds"],
                "state": after["state"],
                "started_at": after["started_at"],
                "ended_at": after["ended_at"],
            }
            _append_activity(
                self.conn,
                entity_type="focus_session",
                entity_id=session_id,
                action=f"focus_{reason}",
                actor=self.actor,
                before={"state": before["state"]},
                after=summary,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return after

    def append_control_audit(
        self,
        *,
        device_id: str,
        action: str,
        command: str,
        result: str,
        detail: str = "",
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        stamp = _now()
        self.conn.execute(
            "INSERT INTO control_audit(at, actor, device_id, action, command, params_json, result, detail) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                stamp,
                self.actor,
                device_id,
                action,
                command,
                json.dumps(params) if params is not None else None,
                result,
                detail[:1000],
            ),
        )
        seq = self.conn.execute("SELECT last_insert_rowid() AS s").fetchone()["s"]
        return {
            "seq": int(seq),
            "at": stamp,
            "actor": self.actor,
            "device_id": device_id,
            "action": action,
            "command": command,
            "params": params,
            "result": result,
            "detail": detail[:1000],
        }

    def list_control_audit(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM control_audit ORDER BY seq DESC LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for row in rows:
            params = None
            if row["params_json"]:
                try:
                    params = json.loads(row["params_json"])
                except json.JSONDecodeError:
                    params = None
            out.append(
                {
                    "seq": row["seq"],
                    "at": row["at"],
                    "actor": row["actor"],
                    "device_id": row["device_id"],
                    "action": row["action"],
                    "command": row["command"],
                    "params": params,
                    "result": row["result"],
                    "detail": row["detail"],
                }
            )
        return out

    def create_vision_attachment(
        self,
        *,
        task_id: str | None,
        project_id: str | None,
        text: str,
        provenance: dict[str, Any],
    ) -> dict[str, Any]:
        stamp = _now()
        ident = f"vis_{uuid.uuid4().hex}"
        attachment = {
            "id": ident,
            "task_id": task_id,
            "project_id": project_id,
            "text": text,
            "source": str(provenance["source"])[:80],
            "captured_at": str(provenance["captured_at"])[:64],
            "model": str(provenance["model"])[:120],
            "endpoint_kind": str(provenance["endpoint_kind"])[:40],
            "created_at": stamp,
        }
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "INSERT INTO vision_attachments("
                "id, task_id, project_id, text, source, captured_at, model, endpoint_kind, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    attachment["id"],
                    attachment["task_id"],
                    attachment["project_id"],
                    attachment["text"],
                    attachment["source"],
                    attachment["captured_at"],
                    attachment["model"],
                    attachment["endpoint_kind"],
                    attachment["created_at"],
                ),
            )
            _append_activity(
                self.conn,
                entity_type="vision_attachment",
                entity_id=ident,
                action="vision_attach",
                actor=self.actor,
                before=None,
                after={
                    "task_id": task_id,
                    "source": attachment["source"],
                    "captured_at": attachment["captured_at"],
                    "model": attachment["model"],
                    "endpoint_kind": attachment["endpoint_kind"],
                },
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return attachment

    def create_project(self, body: dict[str, Any]) -> dict[str, Any]:
        name = _require_str(body, "name", 1, 200)
        status = body.get("status", "active")
        if status not in ("active", "paused", "done", "archived"):
            raise ValidationError("Invalid project status")
        notes = _optional_str(body, "notes", 4000)
        stamp = _now()
        ident = uuid.uuid4().hex
        project = {
            "id": ident,
            "name": name,
            "status": status,
            "notes": notes,
            "revision": 1,
            "created_at": stamp,
            "updated_at": stamp,
            "deleted_at": None,
            "provenance": "owner",
        }
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "INSERT INTO projects(id, name, status, notes, revision, created_at, updated_at, deleted_at, provenance) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    project["id"],
                    project["name"],
                    project["status"],
                    project["notes"],
                    project["revision"],
                    project["created_at"],
                    project["updated_at"],
                    None,
                    project["provenance"],
                ),
            )
            _append_activity(
                self.conn,
                entity_type="project",
                entity_id=ident,
                action="create",
                actor=self.actor,
                before=None,
                after=project,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return project

    def update_project(self, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        expected = body.get("revision")
        if type(expected) is not int:
            raise ValidationError("revision (integer) is required")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM projects WHERE id=? AND deleted_at IS NULL", (project_id,)
            ).fetchone()
            if not row:
                raise NotFoundError("Project not found")
            before = _row_to_project(row)
            if expected != before["revision"]:
                raise ConflictError("Project revision conflict; reload and retry")
            name = _require_str(body, "name", 1, 200) if "name" in body else before["name"]
            status = body.get("status", before["status"])
            if status not in ("active", "paused", "done", "archived"):
                raise ValidationError("Invalid project status")
            notes = _optional_str(body, "notes", 4000) if "notes" in body else before["notes"]
            stamp = _now()
            after = {
                **before,
                "name": name,
                "status": status,
                "notes": notes,
                "revision": before["revision"] + 1,
                "updated_at": stamp,
            }
            self.conn.execute(
                "UPDATE projects SET name=?, status=?, notes=?, revision=?, updated_at=? WHERE id=?",
                (after["name"], after["status"], after["notes"], after["revision"], after["updated_at"], project_id),
            )
            _append_activity(
                self.conn,
                entity_type="project",
                entity_id=project_id,
                action="update",
                actor=self.actor,
                before=before,
                after=after,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except ConflictError:
            self.conn.execute("ROLLBACK")
            raise
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return after

    def create_task(self, body: dict[str, Any]) -> dict[str, Any]:
        # Provenance is assigned by the write path, never by a client label.
        return self._insert_task(body, provenance="owner")

    def capture(self, body: dict[str, Any]) -> dict[str, Any]:
        """Bounded local mobile capture → ordinary task with mobile_capture provenance."""
        # Force open inbox semantics; ignore client status/provenance overrides.
        payload = {
            "title": body.get("title"),
            "notes": body.get("notes", ""),
            "priority": body.get("priority", "normal"),
            "due_on": body.get("due_on"),
            "project_id": body.get("project_id"),
            "status": "open",
        }
        return self._insert_task(payload, provenance="mobile_capture")

    def _insert_task(self, body: dict[str, Any], *, provenance: str) -> dict[str, Any]:
        title = _require_str(body, "title", 1, 240)
        status = body.get("status", "open")
        if status not in ("open", "waiting", "done", "archived"):
            raise ValidationError("Invalid task status")
        priority = body.get("priority", "normal")
        if priority not in ("high", "normal", "low"):
            raise ValidationError("Invalid priority")
        due_on = body.get("due_on") or None
        if due_on is not None:
            due_on = _parse_date(due_on)
        schedule = _parse_schedule_fields(body, existing=None)
        notes = _optional_str(body, "notes", 4000)
        project_id = body.get("project_id") or None
        if project_id is not None and not isinstance(project_id, str):
            raise ValidationError("Invalid project_id")
        if provenance not in ("owner", "mobile_capture"):
            raise ValidationError("Invalid provenance")
        source_key = None
        source = body.get("mail_source")
        if source is not None:
            if provenance != "owner" or not isinstance(source, dict):
                raise ValidationError("Invalid mail source")
            profile = _require_str(source, "profile", 1, 128)
            message_id = _require_str(source, "message_id", 1, 256)
            source_key = json.dumps(["gmail", profile, message_id], separators=(",", ":"))
            provenance = "owner_email"
        stamp = _now()
        ident = uuid.uuid4().hex
        task = {
            "id": ident,
            "project_id": project_id,
            "title": title,
            "status": status,
            "priority": priority,
            "due_on": due_on,
            "scheduled_start": schedule["scheduled_start"],
            "scheduled_end": schedule["scheduled_end"],
            "all_day": schedule["all_day"],
            "notes": notes,
            "revision": 1,
            "created_at": stamp,
            "updated_at": stamp,
            "deleted_at": None,
            "provenance": provenance,
        }
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if source_key:
                existing = self.conn.execute("SELECT * FROM tasks WHERE source_key=?", (source_key,)).fetchone()
                if existing:
                    if existing["deleted_at"]:
                        raise ConflictError("The task from this email was deleted; it will not be recreated automatically")
                    self.conn.execute("COMMIT")
                    return _row_to_task(existing)
            if project_id:
                found = self.conn.execute(
                    "SELECT id FROM projects WHERE id=? AND deleted_at IS NULL", (project_id,)
                ).fetchone()
                if not found:
                    raise ValidationError("project_id does not reference an existing project")
            self.conn.execute(
                "INSERT INTO tasks(id, project_id, title, status, priority, due_on, "
                "scheduled_start, scheduled_end, all_day, notes, revision, "
                "created_at, updated_at, deleted_at, provenance) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    task["id"],
                    task["project_id"],
                    task["title"],
                    task["status"],
                    task["priority"],
                    task["due_on"],
                    task["scheduled_start"],
                    task["scheduled_end"],
                    1 if task["all_day"] else 0,
                    task["notes"],
                    task["revision"],
                    task["created_at"],
                    task["updated_at"],
                    None,
                    task["provenance"],
                ),
            )
            if source_key:
                self.conn.execute("UPDATE tasks SET source_key=? WHERE id=?", (source_key, ident))
            task["source_key"] = source_key
            _append_activity(
                self.conn,
                entity_type="task",
                entity_id=ident,
                action="create",
                actor=self.actor,
                before=None,
                after=task,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return task

    def update_task(self, task_id: str, body: dict[str, Any]) -> dict[str, Any]:
        expected = body.get("revision")
        if type(expected) is not int:
            raise ValidationError("revision (integer) is required")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL", (task_id,)
            ).fetchone()
            if not row:
                raise NotFoundError("Task not found")
            before = _row_to_task(row)
            if expected != before["revision"]:
                raise ConflictError("Task revision conflict; reload and retry")
            title = _require_str(body, "title", 1, 240) if "title" in body else before["title"]
            status = body.get("status", before["status"])
            if status not in ("open", "waiting", "done", "archived"):
                raise ValidationError("Invalid task status")
            priority = body.get("priority", before["priority"])
            if priority not in ("high", "normal", "low"):
                raise ValidationError("Invalid priority")
            if "due_on" in body:
                due_on = body.get("due_on") or None
                if due_on is not None:
                    due_on = _parse_date(due_on)
            else:
                due_on = before["due_on"]
            schedule = _parse_schedule_fields(body, existing=before)
            notes = _optional_str(body, "notes", 4000) if "notes" in body else before["notes"]
            project_id = before["project_id"]
            if "project_id" in body:
                project_id = body.get("project_id") or None
                if project_id is not None and not isinstance(project_id, str):
                    raise ValidationError("Invalid project_id")
                if project_id:
                    found = self.conn.execute(
                        "SELECT id FROM projects WHERE id=? AND deleted_at IS NULL", (project_id,)
                    ).fetchone()
                    if not found:
                        raise ValidationError("project_id does not reference an existing project")
            stamp = _now()
            after = {
                **before,
                "title": title,
                "status": status,
                "priority": priority,
                "due_on": due_on,
                "scheduled_start": schedule["scheduled_start"],
                "scheduled_end": schedule["scheduled_end"],
                "all_day": schedule["all_day"],
                "notes": notes,
                "project_id": project_id,
                "revision": before["revision"] + 1,
                "updated_at": stamp,
            }
            self.conn.execute(
                "UPDATE tasks SET project_id=?, title=?, status=?, priority=?, due_on=?, "
                "scheduled_start=?, scheduled_end=?, all_day=?, notes=?, "
                "revision=?, updated_at=? WHERE id=?",
                (
                    after["project_id"],
                    after["title"],
                    after["status"],
                    after["priority"],
                    after["due_on"],
                    after["scheduled_start"],
                    after["scheduled_end"],
                    1 if after["all_day"] else 0,
                    after["notes"],
                    after["revision"],
                    after["updated_at"],
                    task_id,
                ),
            )
            _append_activity(
                self.conn,
                entity_type="task",
                entity_id=task_id,
                action="update",
                actor=self.actor,
                before=before,
                after=after,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except ConflictError:
            self.conn.execute("ROLLBACK")
            raise
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return after

    def list_activity(self, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 200))
        rows = self.conn.execute(
            "SELECT * FROM activity ORDER BY seq DESC LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for row in rows:
            out.append(
                {
                    "seq": row["seq"],
                    "entity_type": row["entity_type"],
                    "entity_id": row["entity_id"],
                    "at": row["at"],
                    "actor": row["actor"],
                    "action": row["action"],
                    "before": json.loads(row["before_json"]) if row["before_json"] else None,
                    "after": json.loads(row["after_json"]) if row["after_json"] else None,
                }
            )
        return out

    def list_jobs(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM jobs ORDER BY created_at DESC, id DESC"
        ).fetchall()
        return [_row_to_job(r) for r in rows]

    def get_job(self, job_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise NotFoundError("Job not found")
        return _row_to_job(row)

    def create_job(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        job_type = body.get("type")
        if job_type not in JOB_TYPES:
            raise ValidationError("Invalid job type")
        idempotency_key = _require_str(body, "idempotency_key", 1, 200)
        payload = body.get("payload", {})
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            raise ValidationError("payload must be an object")
        max_attempts = body.get("max_attempts", 3)
        if type(max_attempts) is not int or max_attempts < 1 or max_attempts > 20:
            raise ValidationError("Invalid max_attempts")

        existing = self.conn.execute(
            "SELECT * FROM jobs WHERE idempotency_key=?", (idempotency_key,)
        ).fetchone()
        if existing:
            return _row_to_job(existing), False

        stamp = _now()
        ident = uuid.uuid4().hex
        job = {
            "id": ident,
            "type": job_type,
            "state": "queued",
            "idempotency_key": idempotency_key,
            "payload": payload,
            "result": None,
            "lease_until": None,
            "worker_id": None,
            "attempts": 0,
            "max_attempts": max_attempts,
            "last_error": None,
            "created_at": stamp,
            "updated_at": stamp,
            "completed_at": None,
        }
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            # Re-check under lock for concurrent idempotent creates.
            raced = self.conn.execute(
                "SELECT * FROM jobs WHERE idempotency_key=?", (idempotency_key,)
            ).fetchone()
            if raced:
                self.conn.execute("COMMIT")
                return _row_to_job(raced), False
            self.conn.execute(
                "INSERT INTO jobs(id, type, state, idempotency_key, payload_json, result_json, "
                "lease_until, worker_id, attempts, max_attempts, last_error, created_at, updated_at, completed_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    job["id"],
                    job["type"],
                    job["state"],
                    job["idempotency_key"],
                    json.dumps(job["payload"]),
                    None,
                    None,
                    None,
                    job["attempts"],
                    job["max_attempts"],
                    None,
                    job["created_at"],
                    job["updated_at"],
                    None,
                ),
            )
            _append_activity(
                self.conn,
                entity_type="job",
                entity_id=ident,
                action="create",
                actor=self.actor,
                before=None,
                after=job,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return job, True

    def claim_next_job(self, *, worker_id: str, lease_seconds: int = 30) -> dict[str, Any] | None:
        if not isinstance(worker_id, str) or not 1 <= len(worker_id) <= 120:
            raise ValidationError("Invalid worker_id")
        if type(lease_seconds) is not int or lease_seconds < 1 or lease_seconds > 3600:
            raise ValidationError("Invalid lease_seconds")
        now = _now()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM jobs WHERE state IN ('queued', 'failed') "
                "OR (state='active' AND lease_until IS NOT NULL AND lease_until < ?) "
                "ORDER BY created_at ASC, id ASC LIMIT 1",
                (now,),
            ).fetchone()
            if not row:
                self.conn.execute("COMMIT")
                return None
            before = _row_to_job(row)
            lease_until = _iso_after(lease_seconds)
            attempts = before["attempts"] + 1
            stamp = _now()
            self.conn.execute(
                "UPDATE jobs SET state=?, lease_until=?, worker_id=?, attempts=?, updated_at=?, "
                "last_error=NULL WHERE id=?",
                ("active", lease_until, worker_id, attempts, stamp, before["id"]),
            )
            after = {
                **before,
                "state": "active",
                "lease_until": lease_until,
                "worker_id": worker_id,
                "attempts": attempts,
                "updated_at": stamp,
                "last_error": None,
            }
            _append_activity(
                self.conn,
                entity_type="job",
                entity_id=before["id"],
                action="claim",
                actor=worker_id,
                before=before,
                after=after,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return after

    def complete_job(
        self,
        job_id: str,
        *,
        worker_id: str,
        result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if result is not None and not isinstance(result, dict):
            raise ValidationError("result must be an object")
        self._require_worker_id(worker_id)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise NotFoundError("Job not found")
            before = _row_to_job(row)
            if before["state"] != "active":
                raise ValidationError("Job cannot be completed from current state")
            if before["worker_id"] != worker_id:
                raise ConflictError("Job lease owned by another worker")
            stamp = _now()
            after = {
                **before,
                "state": "completed",
                "result": result,
                "lease_until": None,
                "updated_at": stamp,
                "completed_at": stamp,
                "last_error": None,
            }
            self.conn.execute(
                "UPDATE jobs SET state=?, result_json=?, lease_until=NULL, updated_at=?, "
                "completed_at=?, last_error=NULL WHERE id=?",
                (
                    after["state"],
                    json.dumps(result) if result is not None else None,
                    stamp,
                    stamp,
                    job_id,
                ),
            )
            _append_activity(
                self.conn,
                entity_type="job",
                entity_id=job_id,
                action="complete",
                actor=worker_id,
                before=before,
                after=after,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except ConflictError:
            self.conn.execute("ROLLBACK")
            raise
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return after

    def block_job(self, job_id: str, *, worker_id: str, error: str) -> dict[str, Any]:
        return self._terminal_job(
            job_id, worker_id=worker_id, state="blocked", error=error, action="block"
        )

    def fail_job(self, job_id: str, *, worker_id: str, error: str) -> dict[str, Any]:
        """Mark a failed attempt; poison jobs become blocked once max_attempts is reached."""
        if not isinstance(error, str) or not 1 <= len(error) <= 2000:
            raise ValidationError("Invalid error")
        self._require_worker_id(worker_id)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise NotFoundError("Job not found")
            before = _row_to_job(row)
            if before["state"] != "active":
                raise ValidationError("Job cannot fail from current state")
            if before["worker_id"] != worker_id:
                raise ConflictError("Job lease owned by another worker")
            stamp = _now()
            if before["attempts"] >= before["max_attempts"]:
                state = "blocked"
                message = f"max_attempts exceeded: {error}"
                action = "block"
            else:
                state = "failed"
                message = error
                action = "fail"
            after = {
                **before,
                "state": state,
                "last_error": message,
                "lease_until": None,
                "updated_at": stamp,
            }
            self.conn.execute(
                "UPDATE jobs SET state=?, last_error=?, lease_until=NULL, updated_at=? WHERE id=?",
                (state, message, stamp, job_id),
            )
            _append_activity(
                self.conn,
                entity_type="job",
                entity_id=job_id,
                action=action,
                actor=worker_id,
                before=before,
                after=after,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except ConflictError:
            self.conn.execute("ROLLBACK")
            raise
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return after

    def _terminal_job(
        self,
        job_id: str,
        *,
        worker_id: str,
        state: str,
        error: str,
        action: str,
    ) -> dict[str, Any]:
        if state not in {"blocked", "failed"}:
            raise ValidationError("Invalid terminal state")
        if not isinstance(error, str) or not 1 <= len(error) <= 2000:
            raise ValidationError("Invalid error")
        self._require_worker_id(worker_id)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise NotFoundError("Job not found")
            before = _row_to_job(row)
            if before["state"] != "active":
                raise ValidationError("Job cannot be blocked from current state")
            if before["worker_id"] != worker_id:
                raise ConflictError("Job lease owned by another worker")
            stamp = _now()
            after = {
                **before,
                "state": state,
                "last_error": error,
                "lease_until": None,
                "updated_at": stamp,
            }
            self.conn.execute(
                "UPDATE jobs SET state=?, last_error=?, lease_until=NULL, updated_at=? WHERE id=?",
                (state, error, stamp, job_id),
            )
            _append_activity(
                self.conn,
                entity_type="job",
                entity_id=job_id,
                action=action,
                actor=worker_id,
                before=before,
                after=after,
                at=stamp,
            )
            self.conn.execute("COMMIT")
        except ConflictError:
            self.conn.execute("ROLLBACK")
            raise
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return after

    @staticmethod
    def _require_worker_id(worker_id: str) -> None:
        if not isinstance(worker_id, str) or not 1 <= len(worker_id) <= 120:
            raise ValidationError("Invalid worker_id")

    def record_worker_tick(self, worker_id: str, *, detail: str = "offline_tick") -> str:
        if not isinstance(worker_id, str) or not 1 <= len(worker_id) <= 120:
            raise ValidationError("Invalid worker_id")
        stamp = _now()
        self.conn.execute(
            "INSERT INTO worker_ticks(worker_id, last_tick_at, detail) VALUES (?,?,?) "
            "ON CONFLICT(worker_id) DO UPDATE SET last_tick_at=excluded.last_tick_at, "
            "detail=excluded.detail",
            (worker_id, stamp, detail),
        )
        return stamp

    def worker_health(self, *, stale_after_seconds: int = 300) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT last_tick_at, detail FROM worker_ticks ORDER BY last_tick_at DESC LIMIT 1"
        ).fetchone()
        last = row["last_tick_at"] if row else None
        classified = classify_freshness(
            configured=True,
            last_verified_at=last,
            now=datetime.now(timezone.utc),
            stale_after_seconds=stale_after_seconds,
        )
        return {
            "name": "offline_worker",
            "state": classified["state"],
            "last_verified_at": classified["last_verified_at"],
            "detail": (row["detail"] if row else "No worker tick observed yet"),
            "mode": "offline_no_side_effects",
        }

    def today(self) -> dict[str, Any]:
        today = date.today().isoformat()
        tasks = self.list_tasks()
        projects = {p["id"]: p for p in self.list_projects()}
        due_today = []
        overdue = []
        open_tasks = []
        for task in tasks:
            if task["status"] in ("done", "archived"):
                continue
            open_tasks.append(task)
            if task["due_on"] and task["due_on"] < today:
                overdue.append(task)
            elif task["due_on"] == today:
                due_today.append(task)
        jobs = self.list_jobs()
        return {
            "date": today,
            # Defaults are local-dev truthful; HTTP layer overlays packaged identity.
            "mode": "local_development",
            "label": "LOCAL DEVELOPMENT · SYNTHETIC DATA",
            "due_today": due_today,
            "overdue": overdue,
            "open_tasks": open_tasks,
            "projects": list(projects.values()),
            "jobs": jobs,
            "activity": self.list_activity(15),
        }

    def planner(self, *, on: str, view: str = "day") -> dict[str, Any]:
        """Authoritative day/week/month planner projection from task records (no duplicates)."""
        day = _parse_date(on)
        if view not in ("day", "week", "month"):
            raise ValidationError("Invalid planner view")
        if view == "month":
            # Six full ISO weeks covering the focus month (Monday start); `month` names the focus month.
            first = date.fromisoformat(day).replace(day=1)
            start = first - timedelta(days=first.weekday())
            days = [(start + timedelta(days=i)).isoformat() for i in range(42)]
        elif view == "week":
            start = date.fromisoformat(day)
            # ISO week: Monday start.
            start = start - timedelta(days=start.weekday())
            days = [(start + timedelta(days=i)).isoformat() for i in range(7)]
        else:
            days = [day]

        tasks = self.list_tasks()
        projects = self.list_projects()
        projects_by_id = {p["id"]: p for p in projects}
        range_start = days[0]
        range_end = days[-1]

        timed: list[dict[str, Any]] = []
        all_day: list[dict[str, Any]] = []
        unscheduled: list[dict[str, Any]] = []
        overdue: list[dict[str, Any]] = []
        due: list[dict[str, Any]] = []
        seen: set[str] = set()

        for task in tasks:
            if task["status"] == "archived":
                continue
            tid = task["id"]
            start_at = task.get("scheduled_start")
            end_at = task.get("scheduled_end")
            is_all_day = bool(task.get("all_day"))
            due_on = task.get("due_on")

            in_range = False
            if start_at and end_at:
                start_day = start_at[:10]
                end_day = end_at[:10]
                in_range = start_day <= range_end and end_day >= range_start
            elif due_on and range_start <= due_on <= range_end:
                in_range = True

            if task["status"] not in ("done",) and due_on and due_on < range_start:
                overdue.append(task)
            if due_on and due_on in days and task["status"] not in ("done",):
                due.append(task)

            if start_at and end_at and in_range:
                if is_all_day:
                    all_day.append(task)
                else:
                    timed.append(task)
                seen.add(tid)
            elif is_all_day and due_on and due_on in days:
                all_day.append(task)
                seen.add(tid)

            if not start_at and not end_at and task["status"] not in ("done", "archived"):
                # Inbox: not scheduled. Due/overdue still listed separately without duplication
                # in the timeline; inbox keeps a single row for scheduling.
                if tid not in seen:
                    unscheduled.append(task)

        # Gaps describe one day; a month grid has no honest single "free time" answer.
        gaps = [] if view == "month" else _open_gaps(timed, [day])
        conflicts = _schedule_conflicts(timed)
        brief = {
            "date": day,
            "view": view,
            "open_count": sum(1 for t in tasks if t["status"] not in ("done", "archived")),
            "scheduled_count": len(timed) + len(all_day),
            "unscheduled_count": len(unscheduled),
            "overdue_count": len(overdue),
            "due_count": len(due),
            "conflict_count": len(conflicts),
            "gap_count": len(gaps),
        }
        return {
            "date": day,
            "view": view,
            "days": days,
            # Defaults are local-dev truthful; HTTP layer overlays packaged identity.
            "mode": "local_development",
            "label": "LOCAL DEVELOPMENT · SYNTHETIC DATA",
            "timed": timed,
            "all_day": all_day,
            "unscheduled": unscheduled,
            "overdue": overdue,
            "due": due,
            "projects": projects,
            "projects_by_id": projects_by_id,
            "brief": brief,
            "conflicts": conflicts,
            "gaps": gaps,
            "gap_date": day,
            "activity": self.list_activity(12),
        }


def _require_str(body: dict[str, Any], key: str, min_len: int, max_len: int) -> str:
    value = body.get(key, "")
    if not isinstance(value, str):
        raise ValidationError(f"Invalid {key}")
    value = value.strip()
    if not min_len <= len(value) <= max_len:
        raise ValidationError(f"Invalid {key}")
    return value


def _optional_str(body: dict[str, Any], key: str, max_len: int) -> str:
    value = body.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > max_len:
        raise ValidationError(f"Invalid {key}")
    return value.strip()


def _parse_date(value: Any) -> str:
    if not isinstance(value, str):
        raise ValidationError("Invalid due_on")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError("Invalid due_on") from exc
    if parsed.isoformat() != value:
        raise ValidationError("Invalid due_on")
    return value


def _parse_datetime(value: Any, *, field: str) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"Invalid {field}")
    text = value.strip()
    # Accept YYYY-MM-DDTHH:MM[:SS] with optional trailing Z.
    if text.endswith("Z"):
        text = text[:-1]
    try:
        if len(text) == 16:
            parsed = datetime.fromisoformat(text)
            text = parsed.strftime("%Y-%m-%dT%H:%M:00")
        else:
            parsed = datetime.fromisoformat(text)
            text = parsed.strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError as exc:
        raise ValidationError(f"Invalid {field}") from exc
    return text


def _parse_schedule_fields(
    body: dict[str, Any], *, existing: dict[str, Any] | None
) -> dict[str, Any]:
    """Resolve scheduled_start/end/all_day from a create/update body."""
    base_start = existing.get("scheduled_start") if existing else None
    base_end = existing.get("scheduled_end") if existing else None
    base_all_day = bool(existing.get("all_day")) if existing else False

    touching = any(k in body for k in ("scheduled_start", "scheduled_end", "all_day"))
    if not touching and existing is not None:
        return {
            "scheduled_start": base_start,
            "scheduled_end": base_end,
            "all_day": base_all_day,
        }

    if "scheduled_start" in body:
        raw_start = body.get("scheduled_start")
        start = None if raw_start in (None, "") else _parse_datetime(raw_start, field="scheduled_start")
    else:
        start = base_start

    if "scheduled_end" in body:
        raw_end = body.get("scheduled_end")
        end = None if raw_end in (None, "") else _parse_datetime(raw_end, field="scheduled_end")
    else:
        end = base_end

    if "all_day" in body:
        raw_all = body.get("all_day")
        if not isinstance(raw_all, bool):
            raise ValidationError("Invalid all_day")
        all_day = raw_all
    else:
        all_day = base_all_day if touching else False

    if (start is None) != (end is None):
        raise ValidationError("scheduled_start and scheduled_end must both be set or both clear")
    if start is not None and end is not None and end <= start:
        raise ValidationError("scheduled_end must be after scheduled_start")
    if all_day and start is None:
        raise ValidationError("all_day tasks require scheduled_start and scheduled_end")
    return {"scheduled_start": start, "scheduled_end": end, "all_day": all_day}


def _minutes_from_midnight(stamp: str) -> int:
    clock = stamp[11:16]
    hour, minute = clock.split(":")
    return int(hour) * 60 + int(minute)


def _open_gaps(timed: list[dict[str, Any]], days: list[str]) -> list[dict[str, Any]]:
    """Compact open gaps within 08:00–18:00 for the first planner day (brief rail)."""
    if not days:
        return []
    focus = days[0]
    blocks = []
    for task in timed:
        start = task.get("scheduled_start") or ""
        end = task.get("scheduled_end") or ""
        if not start.startswith(focus):
            continue
        blocks.append((_minutes_from_midnight(start), _minutes_from_midnight(end), task["id"]))
    blocks.sort()
    work_start, work_end = 8 * 60, 18 * 60
    gaps: list[dict[str, Any]] = []
    cursor = work_start
    for start_m, end_m, _tid in blocks:
        if start_m > cursor and start_m < work_end:
            gaps.append(
                {
                    "date": focus,
                    "start_minute": cursor,
                    "end_minute": min(start_m, work_end),
                    "minutes": min(start_m, work_end) - cursor,
                }
            )
        cursor = max(cursor, end_m)
    if cursor < work_end:
        gaps.append(
            {
                "date": focus,
                "start_minute": cursor,
                "end_minute": work_end,
                "minutes": work_end - cursor,
            }
        )
    return [g for g in gaps if g["minutes"] >= 30][:8]


def _schedule_conflicts(timed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    ordered = sorted(
        [t for t in timed if t.get("scheduled_start") and t.get("scheduled_end")],
        key=lambda t: t["scheduled_start"],
    )
    for i, left in enumerate(ordered):
        for right in ordered[i + 1 :]:
            if right["scheduled_start"] >= left["scheduled_end"]:
                break
            if right["scheduled_start"] < left["scheduled_end"] and right["scheduled_end"] > left["scheduled_start"]:
                conflicts.append(
                    {
                        "task_ids": [left["id"], right["id"]],
                        "overlap_start": max(left["scheduled_start"], right["scheduled_start"]),
                        "overlap_end": min(left["scheduled_end"], right["scheduled_end"]),
                    }
                )
    return conflicts[:20]
