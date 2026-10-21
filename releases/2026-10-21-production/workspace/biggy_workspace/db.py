"""SQLite schema versioning and connection helpers for the local foundation.

Schema 8 adds chief_outbox_requests. Compatibility fallback for prior schema-7 UI/app:
use THIS module (open_db/migrate) with the prior app — db import closure is stdlib-only
(sqlite3/contextlib/pathlib) and does not import chief_outbox. Old UI has no outbox
routes; coordinator packaging may show the paused-outbox banner from index.html
(`#chief-outbox-paused-banner`). Do not use prior schema-7 db.py against an 8 DB.
No automatic downmigration of live receipts.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 9

MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE projects (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('active', 'paused', 'done', 'archived')),
        notes TEXT NOT NULL DEFAULT '',
        revision INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted_at TEXT,
        provenance TEXT NOT NULL DEFAULT 'synthetic'
    );
    CREATE TABLE tasks (
        id TEXT PRIMARY KEY,
        project_id TEXT REFERENCES projects(id),
        title TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('open', 'waiting', 'done', 'archived')),
        priority TEXT NOT NULL CHECK (priority IN ('high', 'normal', 'low')),
        due_on TEXT,
        notes TEXT NOT NULL DEFAULT '',
        revision INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted_at TEXT,
        provenance TEXT NOT NULL DEFAULT 'synthetic'
    );
    CREATE TABLE activity (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        entity_type TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        at TEXT NOT NULL,
        actor TEXT NOT NULL,
        action TEXT NOT NULL,
        before_json TEXT,
        after_json TEXT
    );
    CREATE INDEX idx_tasks_due ON tasks(due_on);
    CREATE INDEX idx_activity_entity ON activity(entity_type, entity_id);
    """,
    2: """
    CREATE TABLE jobs (
        id TEXT PRIMARY KEY,
        type TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('queued', 'active', 'blocked', 'completed', 'failed')),
        idempotency_key TEXT NOT NULL UNIQUE,
        payload_json TEXT NOT NULL DEFAULT '{}',
        result_json TEXT,
        lease_until TEXT,
        worker_id TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 3,
        last_error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        completed_at TEXT
    );
    CREATE INDEX idx_jobs_state ON jobs(state, created_at);
    CREATE TABLE worker_ticks (
        worker_id TEXT PRIMARY KEY,
        last_tick_at TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    );
    """,
    3: """
    CREATE TABLE owner_auth (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        password_kdf TEXT NOT NULL,
        password_n INTEGER NOT NULL,
        password_r INTEGER NOT NULL,
        password_p INTEGER NOT NULL,
        password_salt TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        rotated_at TEXT NOT NULL
    );
    CREATE TABLE owner_sessions (
        token_hash TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        revoked_at TEXT
    );
    CREATE INDEX idx_owner_sessions_expires ON owner_sessions(expires_at);
    """,
    4: """
    ALTER TABLE tasks ADD COLUMN scheduled_start TEXT;
    ALTER TABLE tasks ADD COLUMN scheduled_end TEXT;
    ALTER TABLE tasks ADD COLUMN all_day INTEGER NOT NULL DEFAULT 0;
    CREATE INDEX idx_tasks_scheduled_start ON tasks(scheduled_start);
    """,
    5: """
    CREATE TABLE focus_sessions (
        id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES tasks(id),
        task_title TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL CHECK (
            state IN ('active', 'paused', 'snoozed', 'completed', 'stopped')
        ),
        duration_seconds INTEGER NOT NULL,
        remaining_seconds INTEGER NOT NULL,
        started_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        ended_at TEXT,
        snooze_until TEXT
    );
    CREATE INDEX idx_focus_sessions_task ON focus_sessions(task_id, started_at);
    CREATE TABLE control_audit (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL,
        actor TEXT NOT NULL,
        device_id TEXT NOT NULL,
        action TEXT NOT NULL,
        command TEXT NOT NULL,
        params_json TEXT,
        result TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX idx_control_audit_at ON control_audit(at);
    CREATE TABLE vision_attachments (
        id TEXT PRIMARY KEY,
        task_id TEXT REFERENCES tasks(id),
        project_id TEXT REFERENCES projects(id),
        text TEXT NOT NULL,
        source TEXT NOT NULL,
        captured_at TEXT NOT NULL,
        model TEXT NOT NULL,
        endpoint_kind TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_vision_attachments_task ON vision_attachments(task_id);
    """,
    6: """
    CREATE TABLE evidence_artifacts (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('screen_capture', 'image_intake')),
        content_type TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        byte_size INTEGER NOT NULL,
        original_bytes BLOB NOT NULL,
        source TEXT NOT NULL,
        host TEXT NOT NULL,
        captured_at TEXT NOT NULL,
        access_scope TEXT NOT NULL CHECK (access_scope IN ('owner_session')),
        task_id TEXT REFERENCES tasks(id),
        project_id TEXT REFERENCES projects(id),
        source_state TEXT NOT NULL CHECK (
            source_state IN ('ok', 'canceled', 'lost', 'changed', 'stale')
        ),
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL
    );
    CREATE INDEX idx_evidence_artifacts_task ON evidence_artifacts(task_id, created_at);
    CREATE INDEX idx_evidence_artifacts_project ON evidence_artifacts(project_id, created_at);
    CREATE TABLE evidence_analyses (
        id TEXT PRIMARY KEY,
        artifact_id TEXT NOT NULL REFERENCES evidence_artifacts(id),
        text TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL,
        endpoint_kind TEXT NOT NULL,
        endpoint_host TEXT,
        available INTEGER NOT NULL CHECK (available IN (0, 1)),
        failure_message TEXT,
        guidance_json TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_evidence_analyses_artifact ON evidence_analyses(artifact_id, created_at);
    """,
}

MIGRATIONS[7] = """
CREATE TABLE IF NOT EXISTS task_source_key_archive (task_id TEXT PRIMARY KEY, source_key TEXT NOT NULL);
ALTER TABLE tasks ADD COLUMN source_key TEXT;
UPDATE tasks SET source_key=(SELECT source_key FROM task_source_key_archive WHERE task_id=tasks.id);
CREATE UNIQUE INDEX idx_tasks_source_key ON tasks(source_key) WHERE source_key IS NOT NULL;
"""

MIGRATIONS[8] = """
CREATE TABLE chief_outbox_requests (
    request_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    task_revision INTEGER NOT NULL,
    title TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    provenance TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL,
    target_chief_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    state TEXT NOT NULL CHECK (
        state IN (
            'queued', 'claimed', 'submitting', 'delivered',
            'acknowledged', 'failed', 'ambiguous'
        )
    ),
    claim_holder TEXT,
    queued_at TEXT NOT NULL,
    claimed_at TEXT,
    submitting_at TEXT,
    delivered_at TEXT,
    acknowledged_at TEXT,
    native_turn_id TEXT,
    response_id TEXT,
    receipt_evidence TEXT,
    failure_reason TEXT,
    ambiguous_reason TEXT
);
CREATE UNIQUE INDEX idx_chief_outbox_payload_hash ON chief_outbox_requests(payload_hash);
CREATE INDEX idx_chief_outbox_state ON chief_outbox_requests(state, queued_at);
"""

# Reversible downgrade scripts (applied newest-first). SQLite 3.35+ DROP COLUMN.
DOWN_MIGRATIONS: dict[int, str] = {
    8: """
    DROP INDEX IF EXISTS idx_chief_outbox_state;
    DROP INDEX IF EXISTS idx_chief_outbox_payload_hash;
    DROP TABLE IF EXISTS chief_outbox_requests;
    """,
    7: """
    INSERT OR REPLACE INTO task_source_key_archive(task_id, source_key)
        SELECT id, source_key FROM tasks WHERE source_key IS NOT NULL;
    DROP INDEX idx_tasks_source_key;
    ALTER TABLE tasks DROP COLUMN source_key;
    """,
    6: """
    DROP INDEX IF EXISTS idx_evidence_analyses_artifact;
    DROP TABLE IF EXISTS evidence_analyses;
    DROP INDEX IF EXISTS idx_evidence_artifacts_project;
    DROP INDEX IF EXISTS idx_evidence_artifacts_task;
    DROP TABLE IF EXISTS evidence_artifacts;
    """,
    5: """
    DROP INDEX IF EXISTS idx_vision_attachments_task;
    DROP TABLE IF EXISTS vision_attachments;
    DROP INDEX IF EXISTS idx_control_audit_at;
    DROP TABLE IF EXISTS control_audit;
    DROP INDEX IF EXISTS idx_focus_sessions_task;
    DROP TABLE IF EXISTS focus_sessions;
    """,
    4: """
    DROP INDEX IF EXISTS idx_tasks_scheduled_start;
    ALTER TABLE tasks DROP COLUMN scheduled_start;
    ALTER TABLE tasks DROP COLUMN scheduled_end;
    ALTER TABLE tasks DROP COLUMN all_day;
    """,
}


class SchemaError(RuntimeError):
    pass


def connect(path: str | Path) -> sqlite3.Connection:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def current_schema_version(conn: sqlite3.Connection) -> int:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    row = conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations").fetchone()
    return int(row["v"])


def migrate(conn: sqlite3.Connection) -> int:
    current = current_schema_version(conn)
    if current > SCHEMA_VERSION:
        raise SchemaError(f"Database schema version {current} is newer than code {SCHEMA_VERSION}")
    for version in range(current + 1, SCHEMA_VERSION + 1):
        sql = MIGRATIONS.get(version)
        if not sql:
            raise SchemaError(f"Missing migration for version {version}")
        # DDL and version must commit together: interruption must not leave an
        # unversioned column that makes the next startup fail with duplicate DDL.
        try:
            conn.executescript("BEGIN IMMEDIATE;\n" + sql +
                f"\nINSERT INTO schema_migrations(version, applied_at) VALUES ({version}, datetime('now'));\nCOMMIT;")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    return SCHEMA_VERSION


def migrate_down(conn: sqlite3.Connection, target_version: int) -> int:
    """Roll schema back to target_version (inclusive floor). Preserves task/project rows."""
    if type(target_version) is not int or isinstance(target_version, bool) or target_version < 0:
        raise SchemaError("Invalid target_version")
    if target_version > SCHEMA_VERSION:
        raise SchemaError(
            f"Cannot migrate down to {target_version}; code supports through {SCHEMA_VERSION}"
        )
    current = current_schema_version(conn)
    if current < target_version:
        raise SchemaError(
            f"Database schema version {current} is already below target {target_version}"
        )
    for version in range(current, target_version, -1):
        sql = DOWN_MIGRATIONS.get(version)
        if not sql:
            raise SchemaError(f"Missing down migration for version {version}")
        try:
            conn.executescript("BEGIN IMMEDIATE;\n" + sql +
                f"\nDELETE FROM schema_migrations WHERE version={version};\nCOMMIT;")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    return current_schema_version(conn)


@contextmanager
def open_db(path: str | Path):
    conn = connect(path)
    try:
        migrate(conn)
        yield conn
    finally:
        conn.close()


# Additive authority identity and mutation receipts; existing rows/IDs untouched.
MIGRATIONS[9] = """
CREATE TABLE workspace_authority(singleton INTEGER PRIMARY KEY CHECK(singleton=1),binding TEXT NOT NULL UNIQUE);
INSERT INTO workspace_authority VALUES(1,'workspace:' || lower(hex(randomblob(16))));
CREATE TABLE workspace_mutation_receipts(binding TEXT NOT NULL, operation_id TEXT NOT NULL,
payload_hash TEXT NOT NULL, actor TEXT NOT NULL, result_json TEXT NOT NULL,
created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(binding,operation_id));
"""
# No destructive downmigration for durable receipts. Roll application routes back
# with this schema9-compatible db module retained; never drop historical receipts.
