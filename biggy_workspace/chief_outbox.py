"""Owner-facing Chief outbox — isolated from jobs; no auto-retry or worker dispatch.

Receipt evidence is coordinator-recorded, not cryptographically authenticated Chief attestation.
"""

from __future__ import annotations

import os
import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from biggy_workspace.store import ConflictError, NotFoundError, ValidationError

# Fixed server-side Chief destinations — never taken from client body.
# New enqueues always route to CURRENT. Legacy stored rows remain byte-exact
# against LEGACY and are recoverable via known-target correlation.
COORDINATOR_TARGET_ID = "01a10bf6-51a8-7df3-a38d-8c291294cc10"
CHIEF_TARGET_ID = os.environ.get("BIGGY_WORKSPACE_CHIEF_PRODUCT_THREAD", COORDINATOR_TARGET_ID)
if not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", CHIEF_TARGET_ID):
    raise ValueError("invalid durable Chief product target")
RETIRED_CHIEF_TARGET_ID = "01a1024e-59d3-759b-bd36-ff88ecba600e"
PREVIOUS_CHIEF_TARGET_ID = "01a0fd9c-0c14-7729-a526-1273cbda903d"
CHIEF_CONVERSATION_ID = "rick-chief"
LEGACY_CHIEF_TARGET_ID = "01a0f370-2d2c-7309-b728-65d14c2c00ec"
KNOWN_CHIEF_TARGETS = frozenset({CHIEF_TARGET_ID, COORDINATOR_TARGET_ID, RETIRED_CHIEF_TARGET_ID, PREVIOUS_CHIEF_TARGET_ID, LEGACY_CHIEF_TARGET_ID})

# Server-validated reserved scope for general (no task) conversation.
GENERAL_SCOPE_ID = "chief_general"
GENERAL_REVISION = 1
GENERAL_TITLE = "Chief general conversation"
GENERAL_NOTES = ""
GENERAL_PROVENANCE = "owner_general"
GENERAL_KIND = "general"

STATES = frozenset(
    {
        "queued",
        "claimed",
        "submitting",
        "delivered",
        "acknowledged",
        "failed",
        "ambiguous",
    }
)

MAX_TITLE = 240
MAX_NOTES = 4000
MAX_QUESTION = 2000
MAX_PROVENANCE = 120
MAX_EVIDENCE = 8000
MAX_TURN_ID = 200
MAX_RESPONSE_ID = 200
MAX_RELAY_ID = 120
MAX_FAIL_REASON = 500
MAX_ASSISTANT_REPLY = 4000
MAX_CONVERSATION = 40
CONVERSATION_TRUNC = 280

REQUEST_ID_RE = re.compile(r"^cobx_[a-f0-9]{16,64}$")
TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

LEGACY_ACK_NO_REPLY = "Acknowledged; reply not recorded"


def chief_connection_metadata() -> dict[str, Any]:
    """Server-owned identity manifest; configuration is not a live connection proof."""
    return {"conversation_id": CHIEF_CONVERSATION_ID,
            "execution_target_id": CHIEF_TARGET_ID,
            "retained_target_ids": sorted(KNOWN_CHIEF_TARGETS),
            "transport": "owner_outbox", "dispatcher_verified": False,
            "send_available": False,
            "state": "disconnected",
            "reason": "Unattended native Chief delivery is not qualified."}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_general_scope(task_id: str) -> bool:
    return task_id == GENERAL_SCOPE_ID


def _validate_known_target_pair(expected: str, stored: str) -> None:
    """Correlation uses the row's stored known target — never rewrite legacy rows."""
    if stored not in KNOWN_CHIEF_TARGETS:
        raise ValidationError("stored_target_chief_id_unknown")
    if expected != stored:
        raise ValidationError("target_chief_id_mismatch")


def canonical_payload(
    *,
    task_id: str,
    revision: int,
    title: str,
    notes: str,
    provenance: str,
    question: str,
    parent_request_id: str | None = None,
    parent_payload_hash: str | None = None,
    kind: str | None = None,
    target_chief_id: str | None = None,
) -> dict[str, Any]:
    # Parent keys appear ONLY when a validated parent is present so legacy
    # hashes/IDs (payloads without parent) stay byte-identical. Never embed
    # parent_payload recursively — only parent_request_id + bounded hash.
    # kind appears ONLY for general scope so existing task payload hashes stay
    # byte-identical when kind is absent.
    target = target_chief_id or CHIEF_TARGET_ID
    if target not in KNOWN_CHIEF_TARGETS:
        raise ValidationError("target_chief_id is fixed server-side")
    payload: dict[str, Any] = {
        "notes": notes,
        "provenance": provenance,
        "question": question,
        "revision": revision,
        "target_chief_id": target,
        "task_id": task_id,
        "title": title,
    }
    if kind is not None:
        payload["kind"] = kind
    if parent_request_id is not None and parent_payload_hash is not None:
        payload["parent_payload_hash"] = parent_payload_hash
        payload["parent_request_id"] = parent_request_id
    return payload


def payload_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def request_id_for_hash(digest: str) -> str:
    return f"cobx_{digest[:32]}"


def _latest_assistant_reply(history: dict[str, Any]) -> dict[str, Any] | None:
    events = history.get("events") if isinstance(history, dict) else None
    if not isinstance(events, list):
        return None
    for ev in reversed(events):
        if isinstance(ev, dict) and ev.get("event") == "assistant_reply":
            return ev
    return None


def _reply_projection(row: sqlite3.Row, history: dict[str, Any] | None = None) -> dict[str, Any]:
    hist = history if history is not None else _parse_evidence_history(row["receipt_evidence"])
    reply = _latest_assistant_reply(hist)
    if reply is not None:
        text = str(reply.get("text") or "")
        return {
            "assistant_reply_recorded": True,
            "assistant_reply_text": text,
            "assistant_reply_status": "recorded",
            "assistant_reply_label": "Recorded Chief reply",
        }
    if row["state"] == "acknowledged":
        return {
            "assistant_reply_recorded": False,
            "assistant_reply_text": "",
            "assistant_reply_status": "acknowledged_reply_not_recorded",
            "assistant_reply_label": LEGACY_ACK_NO_REPLY,
        }
    return {
        "assistant_reply_recorded": False,
        "assistant_reply_text": "",
        "assistant_reply_status": "none",
        "assistant_reply_label": "",
    }


def _row_to_request(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    payload = json.loads(row["payload_json"])
    history = _parse_evidence_history(row["receipt_evidence"])
    reply = _reply_projection(row, history)
    parent_request_id = payload.get("parent_request_id") if isinstance(payload, dict) else None
    parent_payload_hash = payload.get("parent_payload_hash") if isinstance(payload, dict) else None
    return {
        "request_id": row["request_id"],
        "state": row["state"],
        "payload": payload,
        "payload_hash": row["payload_hash"],
        "target_chief_id": row["target_chief_id"],
        "task_id": row["task_id"],
        "task_revision": row["task_revision"],
        "queued_at": row["queued_at"],
        "claimed_at": row["claimed_at"],
        "claim_holder": row["claim_holder"],
        "submitting_at": row["submitting_at"],
        "delivered_at": row["delivered_at"],
        "acknowledged_at": row["acknowledged_at"],
        "native_turn_id": row["native_turn_id"],
        "response_id": row["response_id"],
        "receipt_evidence": row["receipt_evidence"],
        "receipt_kind": "coordinator_recorded",
        "receipt_is_not_native_proof": True,
        "failure_reason": row["failure_reason"],
        "ambiguous_reason": row["ambiguous_reason"],
        "parent_request_id": parent_request_id if isinstance(parent_request_id, str) else None,
        "parent_payload_hash": parent_payload_hash if isinstance(parent_payload_hash, str) else None,
        "assistant_reply_recorded": reply["assistant_reply_recorded"],
        "assistant_reply_text": reply["assistant_reply_text"],
        "assistant_reply_status": reply["assistant_reply_status"],
        "assistant_reply_label": reply["assistant_reply_label"],
        "relay_availability": "UNKNOWN",
        "relay_dependency": "Waiting for active Codex relay — availability UNKNOWN; no Online/Connected/SLA claim",
        "delivery_vs_reply": (
            "Delivery/ack receipt is coordinator-recorded evidence of enqueue and owner-authorized "
            "native readback correlation — not a substantive displayed Chief chat reply. "
            "Record verified Chief reply is a separate owner action."
        ),
        "immutable": True,
        "auto_retry": False,
        "auto_resend": False,
        "collection_at": row["queued_at"],
        "receipt_at": row["acknowledged_at"] if "acknowledged_at" in keys else None,
    }


def _parse_evidence_history(raw: Any) -> dict[str, Any]:
    if not raw:
        return {"schema": "chief_outbox_evidence_history_v1", "events": []}
    if isinstance(raw, dict):
        events = raw.get("events")
        if isinstance(events, list):
            return {"schema": "chief_outbox_evidence_history_v1", "events": list(events)}
    text = str(raw)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and isinstance(parsed.get("events"), list):
            return {
                "schema": "chief_outbox_evidence_history_v1",
                "events": list(parsed["events"]),
            }
    except (TypeError, ValueError, json.JSONDecodeError):
        pass
    return {
        "schema": "chief_outbox_evidence_history_v1",
        "events": [{"event": "legacy_text", "text": text[:MAX_EVIDENCE]}],
    }


def _dump_evidence_history(history: dict[str, Any]) -> str:
    raw = json.dumps(history, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if len(raw) > MAX_EVIDENCE:
        raise ValidationError("receipt_evidence exceeds bound after history append")
    return raw



def _require_str(value: Any, field: str, *, max_len: int, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    if not allow_empty and not value.strip():
        raise ValidationError(f"{field} is required")
    if len(value) > max_len:
        raise ValidationError(f"{field} exceeds {max_len} characters")
    return value


def _validate_freeze(body: dict[str, Any], *, parent_row: sqlite3.Row | None = None) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValidationError("JSON body must be an object")
    task_id = _require_str(body.get("task_id"), "task_id", max_len=80).strip()
    if not TASK_ID_RE.match(task_id):
        raise ValidationError("invalid task_id")
    general = _is_general_scope(task_id)
    raw_kind = body.get("kind")
    if general:
        if raw_kind not in (None, "", GENERAL_KIND):
            raise ValidationError("general_kind_invalid")
        revision = GENERAL_REVISION
        if body.get("revision") not in (None, GENERAL_REVISION):
            raise ValidationError("general_revision_fixed")
        title = GENERAL_TITLE
        notes = GENERAL_NOTES
        provenance = GENERAL_PROVENANCE
        kind = GENERAL_KIND
    else:
        if raw_kind not in (None, ""):
            raise ValidationError("kind_not_allowed_for_task")
        revision = body.get("revision")
        if type(revision) is not int or isinstance(revision, bool) or revision < 1:
            raise ValidationError("revision must be a positive integer")
        title = _require_str(body.get("title"), "title", max_len=MAX_TITLE)
        notes = _require_str(body.get("notes", ""), "notes", max_len=MAX_NOTES, allow_empty=True)
        provenance = _require_str(
            body.get("provenance", "owner"), "provenance", max_len=MAX_PROVENANCE, allow_empty=True
        )
        kind = None
    question = _require_str(body.get("question"), "question", max_len=MAX_QUESTION).strip()
    # Client may not substitute target; new enqueues always use CURRENT.
    if "target_chief_id" in body and body.get("target_chief_id") not in (None, "", CHIEF_TARGET_ID):
        raise ValidationError("target_chief_id is fixed server-side")

    parent_request_id: str | None = None
    parent_payload_hash: str | None = None
    raw_parent = body.get("parent_request_id")
    if raw_parent is not None and raw_parent != "":
        parent_request_id = _require_str(raw_parent, "parent_request_id", max_len=80).strip()
        if not REQUEST_ID_RE.match(parent_request_id):
            raise ValidationError("invalid parent_request_id")
        if parent_row is None:
            raise ValidationError("parent_request_id requires resolved parent")
        if parent_row["request_id"] != parent_request_id:
            raise ValidationError("parent_request_id_mismatch")
        if parent_row["target_chief_id"] not in KNOWN_CHIEF_TARGETS:
            raise ValidationError("parent_target_chief_id_mismatch")
        if parent_row["task_id"] != task_id:
            raise ValidationError("parent_task_id_mismatch")
        parent_payload_hash = str(parent_row["payload_hash"] or "").strip()
        if len(parent_payload_hash) != 64 or any(
            ch not in "0123456789abcdef" for ch in parent_payload_hash
        ):
            raise ValidationError("parent_payload_hash_invalid")
        if "parent_payload" in body and body.get("parent_payload") not in (None, ""):
            raise ValidationError("parent_payload_not_accepted")

    payload = canonical_payload(
        task_id=task_id,
        revision=revision,
        title=title,
        notes=notes,
        provenance=provenance or "owner",
        question=question,
        parent_request_id=parent_request_id,
        parent_payload_hash=parent_payload_hash,
        kind=kind,
        target_chief_id=CHIEF_TARGET_ID,
    )
    digest = payload_hash(payload)
    request_id = body.get("request_id")
    if request_id is None or request_id == "":
        request_id = request_id_for_hash(digest)
    else:
        request_id = _require_str(request_id, "request_id", max_len=80).strip()
        if not REQUEST_ID_RE.match(request_id):
            raise ValidationError("invalid request_id")
    return {
        "request_id": request_id,
        "payload": payload,
        "payload_hash": digest,
        "task_id": task_id,
        "task_revision": revision,
        "title": title,
        "notes": notes,
        "provenance": provenance or "owner",
        "question": question,
        "parent_request_id": parent_request_id,
        "parent_payload_hash": parent_payload_hash,
        "is_general": general,
    }


class ChiefOutbox:
    """Transactional outbox store. Separate from jobs; no lease expiry or worker ticks."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _verify_live_task_snapshot(self, frozen: dict[str, Any]) -> None:
        """Require live non-deleted task with exact revision/title/notes/provenance."""
        row = self.conn.execute(
            "SELECT id, revision, title, notes, provenance, deleted_at FROM tasks WHERE id=?",
            (frozen["task_id"],),
        ).fetchone()
        if row is None:
            raise NotFoundError("task_not_found")
        if row["deleted_at"] is not None:
            raise ConflictError("task_deleted")
        if int(row["revision"]) != int(frozen["task_revision"]):
            raise ConflictError("task_revision_mismatch")
        if row["title"] != frozen["title"]:
            raise ConflictError("task_snapshot_mismatch")
        if row["notes"] != frozen["notes"]:
            raise ConflictError("task_snapshot_mismatch")
        if row["provenance"] != frozen["provenance"]:
            raise ConflictError("task_snapshot_mismatch")

    def enqueue(self, body: dict[str, Any]) -> dict[str, Any]:
        raw_parent = (body or {}).get("parent_request_id") if isinstance(body, dict) else None
        parent_row = None
        if raw_parent is not None and raw_parent != "":
            parent_id = _require_str(raw_parent, "parent_request_id", max_len=80).strip()
            if not REQUEST_ID_RE.match(parent_id):
                raise ValidationError("invalid parent_request_id")
            parent_row = self.conn.execute(
                "SELECT * FROM chief_outbox_requests WHERE request_id=?",
                (parent_id,),
            ).fetchone()
            if parent_row is None:
                raise NotFoundError("parent_not_found")
        frozen = _validate_freeze(body, parent_row=parent_row)
        request_id = frozen["request_id"]
        digest = frozen["payload_hash"]
        payload_json = json.dumps(frozen["payload"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        now = _now()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            # Re-resolve parent inside the lock so validation stays atomic.
            locked_parent = None
            if frozen.get("parent_request_id"):
                locked_parent = self.conn.execute(
                    "SELECT * FROM chief_outbox_requests WHERE request_id=?",
                    (frozen["parent_request_id"],),
                ).fetchone()
                if locked_parent is None:
                    raise NotFoundError("parent_not_found")
                frozen = _validate_freeze(body, parent_row=locked_parent)
                request_id = frozen["request_id"]
                digest = frozen["payload_hash"]
                payload_json = json.dumps(
                    frozen["payload"], sort_keys=True, separators=(",", ":"), ensure_ascii=False
                )
            existing = self.conn.execute(
                "SELECT * FROM chief_outbox_requests WHERE request_id=?",
                (request_id,),
            ).fetchone()
            if existing is not None:
                if existing["payload_hash"] != digest:
                    raise ConflictError("request_id_hash_conflict")
                # Already-accepted identical freeze — return even if task later changed.
                self.conn.execute("COMMIT")
                return _row_to_request(existing)
            by_hash = self.conn.execute(
                "SELECT * FROM chief_outbox_requests WHERE payload_hash=?",
                (digest,),
            ).fetchone()
            if by_hash is not None:
                # Same accepted payload under hash key — no novel stale queue.
                self.conn.execute("COMMIT")
                return _row_to_request(by_hash)
            # New queue only after live task snapshot verification (general scope skips).
            if not frozen.get("is_general"):
                self._verify_live_task_snapshot(frozen)
            else:
                # Refuse inventing a fake tasks row for general conversation.
                existing_task = self.conn.execute(
                    "SELECT id FROM tasks WHERE id=?", (frozen["task_id"],)
                ).fetchone()
                if existing_task is not None:
                    raise ConflictError("general_scope_collides_with_task")
            self.conn.execute(
                "INSERT INTO chief_outbox_requests("
                "request_id, task_id, task_revision, title, notes, provenance, question, "
                "target_chief_id, payload_json, payload_hash, state, claim_holder, "
                "queued_at, claimed_at, submitting_at, delivered_at, acknowledged_at, "
                "native_turn_id, response_id, receipt_evidence, failure_reason, ambiguous_reason"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    request_id,
                    frozen["task_id"],
                    frozen["task_revision"],
                    frozen["title"],
                    frozen["notes"],
                    frozen["provenance"],
                    frozen["question"],
                    CHIEF_TARGET_ID,
                    payload_json,
                    digest,
                    "queued",
                    None,
                    now,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                ),
            )
            row = self.conn.execute(
                "SELECT * FROM chief_outbox_requests WHERE request_id=?",
                (request_id,),
            ).fetchone()
            self.conn.execute("COMMIT")
            return _row_to_request(row)
        except (ConflictError, NotFoundError, ValidationError):
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        except sqlite3.IntegrityError as exc:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise ConflictError("request_id_conflict") from exc
        except Exception:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def get(self, request_id: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT * FROM chief_outbox_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError("not_found")
        return _row_to_request(row)

    def list_requests(self, *, limit: int = 20, task_id: str | None = None) -> list[dict[str, Any]]:
        if type(limit) is not int or isinstance(limit, bool) or limit < 1 or limit > 50:
            raise ValidationError("limit must be 1..50")
        if task_id is not None and task_id != "":
            tid = _require_str(task_id, "task_id", max_len=80).strip()
            if not TASK_ID_RE.match(tid):
                raise ValidationError("invalid task_id")
            rows = self.conn.execute(
                "SELECT * FROM chief_outbox_requests WHERE task_id=? "
                "ORDER BY queued_at DESC, request_id DESC LIMIT ?",
                (tid, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM chief_outbox_requests ORDER BY queued_at DESC, request_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row_to_request(r) for r in rows]

    def conversation_for_task(self, task_id: str, *, limit: int = MAX_CONVERSATION) -> dict[str, Any]:
        """Latest bounded turns for one task, chronological display, older omitted counted."""
        tid = _require_str(task_id, "task_id", max_len=80).strip()
        if not TASK_ID_RE.match(tid):
            raise ValidationError("invalid task_id")
        if type(limit) is not int or isinstance(limit, bool) or limit < 1 or limit > MAX_CONVERSATION:
            raise ValidationError(f"limit must be 1..{MAX_CONVERSATION}")
        total = int(
            self.conn.execute(
                "SELECT COUNT(*) AS c FROM chief_outbox_requests WHERE task_id=?",
                (tid,),
            ).fetchone()["c"]
        )
        # Latest N by queue time, then chronological for display so new replies stay visible.
        latest_rows = self.conn.execute(
            "SELECT * FROM chief_outbox_requests WHERE task_id=? "
            "ORDER BY queued_at DESC, request_id DESC LIMIT ?",
            (tid, limit),
        ).fetchall()
        rows = list(reversed(latest_rows))
        omitted_older = max(0, total - len(rows))
        turns: list[dict[str, Any]] = []
        for row in rows:
            req = _row_to_request(row)
            q = str((req.get("payload") or {}).get("question") or row["question"] or "")
            reply_text = req["assistant_reply_text"] if req["assistant_reply_recorded"] else ""
            q_trunc = len(q) > CONVERSATION_TRUNC
            a_trunc = len(reply_text) > CONVERSATION_TRUNC
            turns.append(
                {
                    "request_id": req["request_id"],
                    "parent_request_id": req.get("parent_request_id"),
                    "parent_payload_hash": req.get("parent_payload_hash"),
                    "state": req["state"],
                    "queued_at": req["queued_at"],
                    "acknowledged_at": req["acknowledged_at"],
                    "payload_hash": req["payload_hash"],
                    "target_chief_id": req["target_chief_id"],
                    "question": q,
                    "question_truncated": q[:CONVERSATION_TRUNC]
                    + ("…" if q_trunc else ""),
                    "assistant_reply_status": req["assistant_reply_status"],
                    "assistant_reply_label": req["assistant_reply_label"],
                    "assistant_reply_text": reply_text,
                    "assistant_reply_truncated": (
                        reply_text[:CONVERSATION_TRUNC]
                        + ("…" if a_trunc else "")
                        if reply_text
                        else (
                            LEGACY_ACK_NO_REPLY
                            if req["assistant_reply_status"] == "acknowledged_reply_not_recorded"
                            else ""
                        )
                    ),
                    "truncated": bool(q_trunc or a_trunc),
                    "relay_availability": "UNKNOWN",
                }
            )
        return {
            "conversation_id": CHIEF_CONVERSATION_ID,
            "execution_target_id": CHIEF_TARGET_ID,
            "task_id": tid,
            "turns": turns,
            "returned": len(turns),
            "total": total,
            "omitted_older": omitted_older,
            "truncated": omitted_older > 0,
            "relay_availability": "UNKNOWN",
            "manual_refresh_only": True,
            "auto_submit": False,
            "copy_fallback": True,
            "plain_text_only": True,
        }

    def _locked_row(self, request_id: str) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM chief_outbox_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError("not_found")
        return row

    def claim(self, request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        relay = _require_str((body or {}).get("relay_id"), "relay_id", max_len=MAX_RELAY_ID).strip()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self._locked_row(request_id)
            # Explicit same-holder resume after reload — never automatic foreign takeover.
            if (
                row["claim_holder"] == relay
                and row["state"] in ("claimed", "submitting", "ambiguous")
            ):
                self.conn.execute("COMMIT")
                return _row_to_request(row)
            if row["state"] != "queued":
                raise ConflictError("invalid_transition")
            now = _now()
            cur = self.conn.execute(
                "UPDATE chief_outbox_requests SET state=?, claim_holder=?, claimed_at=? "
                "WHERE request_id=? AND state='queued' AND claim_holder IS NULL",
                ("claimed", relay, now, request_id),
            )
            if cur.rowcount != 1:
                raise ConflictError("claim_conflict")
            row = self._locked_row(request_id)
            self.conn.execute("COMMIT")
            return _row_to_request(row)
        except (ConflictError, NotFoundError, ValidationError):
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def mark_submitting(self, request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        relay = _require_str(
            (body or {}).get("relay_id", ""), "relay_id", max_len=MAX_RELAY_ID
        ).strip()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self._locked_row(request_id)
            if row["state"] != "claimed":
                raise ConflictError("invalid_transition")
            if row["claim_holder"] != relay:
                raise ConflictError("claim_holder_mismatch")
            now = _now()
            self.conn.execute(
                "UPDATE chief_outbox_requests SET state=?, submitting_at=? WHERE request_id=?",
                ("submitting", now, request_id),
            )
            row = self._locked_row(request_id)
            self.conn.execute("COMMIT")
            return _row_to_request(row)
        except (ConflictError, NotFoundError, ValidationError):
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def mark_failed(self, request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Pre-send failure only (claimed, before/without submitting). Never auto-requeues."""
        relay = _require_str(
            (body or {}).get("relay_id", ""), "relay_id", max_len=MAX_RELAY_ID
        ).strip()
        reason = _require_str(
            (body or {}).get("reason", "pre_send_failure"),
            "reason",
            max_len=MAX_FAIL_REASON,
        )
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self._locked_row(request_id)
            if row["state"] != "claimed":
                raise ConflictError("invalid_transition")
            if row["claim_holder"] != relay:
                raise ConflictError("claim_holder_mismatch")
            self.conn.execute(
                "UPDATE chief_outbox_requests SET state=?, failure_reason=? WHERE request_id=?",
                ("failed", reason, request_id),
            )
            row = self._locked_row(request_id)
            self.conn.execute("COMMIT")
            return _row_to_request(row)
        except (ConflictError, NotFoundError, ValidationError):
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def mark_ambiguous(self, request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Post-submit ambiguous outcome. Never automatically requeues or resends."""
        relay = _require_str(
            (body or {}).get("relay_id", ""), "relay_id", max_len=MAX_RELAY_ID
        ).strip()
        reason = _require_str(
            (body or {}).get("reason", "post_submit_ambiguous"),
            "reason",
            max_len=MAX_FAIL_REASON,
        )
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self._locked_row(request_id)
            if row["state"] != "submitting":
                raise ConflictError("invalid_transition")
            if row["claim_holder"] != relay:
                raise ConflictError("claim_holder_mismatch")
            now = _now()
            history = _parse_evidence_history(row["receipt_evidence"])
            history["events"].append(
                {
                    "event": "ambiguous",
                    "at": now,
                    "relay_id": relay,
                    "reason": reason,
                }
            )
            evidence_blob = _dump_evidence_history(history)
            self.conn.execute(
                "UPDATE chief_outbox_requests SET state=?, ambiguous_reason=?, receipt_evidence=? "
                "WHERE request_id=?",
                ("ambiguous", reason, evidence_blob, request_id),
            )
            row = self._locked_row(request_id)
            self.conn.execute("COMMIT")
            return _row_to_request(row)
        except (ConflictError, NotFoundError, ValidationError):
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def mark_delivered(self, request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Delivered from submitting, or evidence-only recovery from ambiguous.

        Ambiguous→delivered keeps the same request_id/hash/target/claim_holder.
        Requires native_turn_id plus bounded correlation evidence. Typed IDs alone
        are coordinator-recorded — not native cryptographic proof. UI must supply
        owner-authorized native readback (native_readback_authorized=true).
        """
        relay = _require_str(
            (body or {}).get("relay_id", ""), "relay_id", max_len=MAX_RELAY_ID
        ).strip()
        turn_id = _require_str(
            (body or {}).get("native_turn_id"), "native_turn_id", max_len=MAX_TURN_ID
        ).strip()
        if not turn_id:
            raise ValidationError("native_turn_id is required")
        expected_hash = _require_str(
            (body or {}).get("payload_hash"), "payload_hash", max_len=128
        ).strip()
        expected_target = _require_str(
            (body or {}).get("target_chief_id"), "target_chief_id", max_len=80
        ).strip()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self._locked_row(request_id)
            state = row["state"]
            if state not in ("submitting", "ambiguous"):
                raise ConflictError("invalid_transition")
            if row["claim_holder"] != relay:
                raise ConflictError("claim_holder_mismatch")
            if expected_hash != row["payload_hash"]:
                raise ValidationError("payload_hash_mismatch")
            _validate_known_target_pair(expected_target, row["target_chief_id"])

            history = _parse_evidence_history(row["receipt_evidence"])
            evidence_blob = row["receipt_evidence"]
            if state == "ambiguous":
                corr = _require_str(
                    (body or {}).get("receipt_evidence")
                    or (body or {}).get("correlation_evidence"),
                    "receipt_evidence",
                    max_len=MAX_EVIDENCE,
                ).strip()
                if not corr:
                    raise ValidationError("receipt_evidence is required for ambiguous recovery")
                if (body or {}).get("native_readback_authorized") is not True:
                    raise ValidationError("native_readback_authorized_required")
                # Preserve original ambiguous_reason; append resolution history only.
                if not row["ambiguous_reason"]:
                    raise ConflictError("ambiguous_reason_missing")
                now = _now()
                history["events"].append(
                    {
                        "event": "ambiguous_to_delivered",
                        "at": now,
                        "actor": relay,
                        "native_turn_id": turn_id,
                        "correlation_evidence": corr,
                        "original_ambiguous_reason": row["ambiguous_reason"],
                        "receipt_kind": "coordinator_recorded",
                        "not_native_proof": True,
                    }
                )
                evidence_blob = _dump_evidence_history(history)
                self.conn.execute(
                    "UPDATE chief_outbox_requests SET state=?, delivered_at=?, native_turn_id=?, "
                    "receipt_evidence=? WHERE request_id=?",
                    ("delivered", now, turn_id, evidence_blob, request_id),
                )
            else:
                now = _now()
                self.conn.execute(
                    "UPDATE chief_outbox_requests SET state=?, delivered_at=?, native_turn_id=? "
                    "WHERE request_id=?",
                    ("delivered", now, turn_id, request_id),
                )
            row = self._locked_row(request_id)
            self.conn.execute("COMMIT")
            return _row_to_request(row)
        except (ConflictError, NotFoundError, ValidationError):
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def mark_acknowledged(self, request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        relay = _require_str(
            (body or {}).get("relay_id", ""), "relay_id", max_len=MAX_RELAY_ID
        ).strip()
        response_id = _require_str(
            (body or {}).get("response_id"), "response_id", max_len=MAX_RESPONSE_ID
        ).strip()
        evidence = _require_str(
            (body or {}).get("receipt_evidence"), "receipt_evidence", max_len=MAX_EVIDENCE
        )
        if not evidence.strip():
            raise ValidationError("receipt_evidence is required")
        turn_id = _require_str(
            (body or {}).get("native_turn_id"), "native_turn_id", max_len=MAX_TURN_ID
        ).strip()
        expected_hash = _require_str(
            (body or {}).get("payload_hash"), "payload_hash", max_len=128
        ).strip()
        expected_target = _require_str(
            (body or {}).get("target_chief_id"), "target_chief_id", max_len=80
        ).strip()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self._locked_row(request_id)
            if row["state"] != "delivered":
                raise ConflictError("invalid_transition")
            if row["claim_holder"] != relay:
                raise ConflictError("claim_holder_mismatch")
            if expected_hash != row["payload_hash"]:
                raise ValidationError("payload_hash_mismatch")
            _validate_known_target_pair(expected_target, row["target_chief_id"])
            if turn_id != row["native_turn_id"]:
                raise ValidationError("native_turn_id_mismatch")
            now = _now()
            history = _parse_evidence_history(row["receipt_evidence"])
            history["events"].append(
                {
                    "event": "acknowledged",
                    "at": now,
                    "actor": relay,
                    "response_id": response_id,
                    "receipt_evidence": evidence,
                    "receipt_kind": "coordinator_recorded",
                    "not_native_proof": True,
                    "note": "delivery_ack_receipt_not_chat_reply",
                }
            )
            evidence_blob = _dump_evidence_history(history)
            self.conn.execute(
                "UPDATE chief_outbox_requests SET state=?, acknowledged_at=?, response_id=?, "
                "receipt_evidence=? WHERE request_id=?",
                ("acknowledged", now, response_id, evidence_blob, request_id),
            )
            row = self._locked_row(request_id)
            self.conn.execute("COMMIT")
            return _row_to_request(row)
        except (ConflictError, NotFoundError, ValidationError):
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def record_reply(self, request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Coordinator Record verified Chief reply — separate from delivery/ack receipt.

        Same immutable request_id/hash/target/claim_holder/native_turn_id/response_id.
        Appends structured assistant_reply into receipt_evidence history without
        mutating prior acknowledgment/recovery/ambiguity events. Never resends.
        """
        relay = _require_str(
            (body or {}).get("relay_id", ""), "relay_id", max_len=MAX_RELAY_ID
        ).strip()
        response_id = _require_str(
            (body or {}).get("response_id"), "response_id", max_len=MAX_RESPONSE_ID
        ).strip()
        turn_id = _require_str(
            (body or {}).get("native_turn_id"), "native_turn_id", max_len=MAX_TURN_ID
        ).strip()
        expected_hash = _require_str(
            (body or {}).get("payload_hash"), "payload_hash", max_len=128
        ).strip()
        expected_target = _require_str(
            (body or {}).get("target_chief_id"), "target_chief_id", max_len=80
        ).strip()
        text = _require_str(
            (body or {}).get("assistant_text")
            if (body or {}).get("assistant_text") is not None
            else (body or {}).get("text"),
            "assistant_text",
            max_len=MAX_ASSISTANT_REPLY,
        )
        if not text.strip():
            raise ValidationError("assistant_text is required")
        # Plain text only — reject control chars that enable HTML/execution vectors in UI.
        if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in text):
            raise ValidationError("assistant_text_must_be_plain")
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self._locked_row(request_id)
            if row["state"] != "acknowledged":
                raise ConflictError("invalid_transition")
            if row["claim_holder"] != relay:
                raise ConflictError("claim_holder_mismatch")
            if expected_hash != row["payload_hash"]:
                raise ValidationError("payload_hash_mismatch")
            _validate_known_target_pair(expected_target, row["target_chief_id"])
            if turn_id != row["native_turn_id"]:
                raise ValidationError("native_turn_id_mismatch")
            if response_id != row["response_id"]:
                raise ValidationError("response_id_mismatch")

            history = _parse_evidence_history(row["receipt_evidence"])
            prior_events = list(history.get("events") or [])
            existing_reply = None
            for ev in prior_events:
                if (
                    isinstance(ev, dict)
                    and ev.get("event") == "assistant_reply"
                    and ev.get("response_id") == response_id
                ):
                    existing_reply = ev
                    break
            if existing_reply is not None:
                prior_text = str(existing_reply.get("text") or "")
                if prior_text != text:
                    raise ConflictError("duplicate_response_id_different_text")
                # Idempotent same-text re-record — no history mutation.
                self.conn.execute("COMMIT")
                return _row_to_request(row)

            now = _now()
            history["events"].append(
                {
                    "event": "assistant_reply",
                    "at": now,
                    "actor": relay,
                    "response_id": response_id,
                    "native_turn_id": turn_id,
                    "text": text,
                    "receipt_kind": "coordinator_recorded",
                    "not_native_proof": True,
                    "note": "verified_chief_reply_not_delivery_ack",
                }
            )
            # Overflow check before write — prior history retained on failure.
            evidence_blob = _dump_evidence_history(history)
            self.conn.execute(
                "UPDATE chief_outbox_requests SET receipt_evidence=? WHERE request_id=?",
                (evidence_blob, request_id),
            )
            row = self._locked_row(request_id)
            # Guard: prior events still present after append.
            after = _parse_evidence_history(row["receipt_evidence"])
            if len(after.get("events") or []) < len(prior_events) + 1:
                raise ConflictError("history_append_lost")
            for ev in prior_events:
                if ev not in after["events"]:
                    raise ConflictError("history_append_lost")
            self.conn.execute("COMMIT")
            return _row_to_request(row)
        except (ConflictError, NotFoundError, ValidationError):
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise


def new_relay_token() -> str:
    return f"relay_{uuid.uuid4().hex[:16]}"
