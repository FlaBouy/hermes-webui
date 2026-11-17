"""Dependency-free, local review toolkit; source systems keep their records."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol


class Denied(ValueError):
    pass


class Conflict(ValueError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timezone required")
    return dt.astimezone(timezone.utc)


def fresh(value, now, max_age):
    age = (timestamp(now) - timestamp(value)).total_seconds()
    return 0 <= age <= max_age


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value):
        raise ValueError("Invalid identifier")
    return value


class SnapshotAdapter(Protocol):
    """Composition seam, never a public production interface."""
    def snapshot(self) -> dict: ...


class UnavailableAdapter:
    def snapshot(self):
        raise Denied("No qualified source adapter")


class MockAdapter:
    def __init__(self, value):
        self.value = json.loads(canonical(value))

    def snapshot(self):
        return json.loads(canonical(self.value))


class ReviewStore:
    """Local-only derivations. No task lifecycle, outbox, lease or approval tables."""
    def __init__(self, path):
        path = Path(path)
        # The caller must provide a trusted local directory, never an SMB database.
        if str(path).startswith(("\\\\", "//")) or (path.drive and path.drive.upper() == "P:"):
            raise Denied("Shared database forbidden")
        self.db = sqlite3.connect(path, timeout=5)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS metadata(version INTEGER NOT NULL);
        INSERT INTO metadata SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM metadata);
        CREATE TABLE IF NOT EXISTS records(
          kind TEXT NOT NULL, id TEXT NOT NULL, hash TEXT NOT NULL, body TEXT NOT NULL,
          PRIMARY KEY(kind,id));
        CREATE TABLE IF NOT EXISTS receipts(
          seq INTEGER PRIMARY KEY, body TEXT NOT NULL, hash TEXT NOT NULL);
        """)
        if self.db.execute("SELECT version FROM metadata").fetchall() != [(1,)]:
            self.db.close()
            raise Denied("Unsupported state version")

    def close(self):
        self.db.close()

    def record(self, kind, key, body):
        """An ID is immutable; conflicts roll back record and receipt together."""
        identifier(key)
        encoded, hashed = canonical(body), digest(body)
        with self.db:
            old = self.db.execute("SELECT hash FROM records WHERE kind=? AND id=?", (kind, key)).fetchone()
            if old:
                if old[0] != hashed:
                    raise Conflict("ID already frozen with different content")
                return json.loads(self.db.execute("SELECT body FROM records WHERE kind=? AND id=?", (kind, key)).fetchone()[0])
            self.db.execute("INSERT INTO records VALUES(?,?,?,?)", (kind, key, hashed, encoded))
            prev = self.db.execute("SELECT hash FROM receipts ORDER BY seq DESC LIMIT 1").fetchone()
            receipt = {"schema": "armory.receipt.v1", "kind": kind, "record_id": key,
                       "recorded_at": datetime.now(timezone.utc).isoformat(),
                       "record_sha256": hashed, "previous_sha256": prev[0] if prev else None}
            self.db.execute("INSERT INTO receipts(body,hash) VALUES(?,?)", (canonical(receipt), digest(receipt)))
        return json.loads(encoded)

    def get(self, kind, key):
        row = self.db.execute("SELECT body,hash FROM records WHERE kind=? AND id=?", (kind, key)).fetchone()
        if not row:
            raise KeyError(key)
        body = json.loads(row[0])
        if digest(body) != row[1]:
            raise Conflict("Stored content integrity failure")
        return body

    def verify_receipts(self):
        previous = None
        for encoded, hashed in self.db.execute("SELECT body,hash FROM receipts ORDER BY seq"):
            body = json.loads(encoded)
            if digest(body) != hashed or body["previous_sha256"] != previous:
                raise Conflict("Receipt chain integrity failure")
            record = self.get(body["kind"], body["record_id"])
            if digest(record) != body["record_sha256"]:
                raise Conflict("Receipt content mismatch")
            previous = hashed
        return previous


class Armory:
    READS = frozenset({"registry", "supervise", "continuity", "route", "brief", "dependencies", "release", "verify"})

    def __init__(self, store, *, grants=None, registry=None, roots=None, adapter=None):
        # Grants originate from the embedding trusted host, never tool arguments.
        self.store = store
        self.grants = frozenset(grants or ())
        self.registry = json.loads(canonical(registry or {}))
        self.roots = {k: Path(v).resolve() for k, v in (roots or {}).items()}
        self.adapter = adapter or UnavailableAdapter()

    def require(self, action):
        if action not in self.grants or action not in self.READS | {"propose", "incident", "checkpoint"}:
            raise Denied("Capability unavailable: " + action)

    def fleet(self):
        self.require("registry")
        return {"schema": "armory.registry.v1", "nodes": self.registry, "authority": "configuration, not live qualification"}

    def snapshot(self):
        data = self.adapter.snapshot()
        if data.get("schema") != "armory.lifecycle-view.v1":
            raise ValueError("Unsupported lifecycle contract")
        timestamp(data["observed_at"])
        identifier(data["source"])
        if not isinstance(data.get("tasks"), list) or len(data["tasks"]) > 10000:
            raise ValueError("Invalid or oversized task snapshot")
        seen = set()
        for task in data["tasks"]:
            key = identifier(task["task_id"])
            if key in seen or type(task["revision"]) is not int or task["revision"] < 1:
                raise ValueError("Duplicate task or invalid revision")
            seen.add(key)
            if not isinstance(task["dependencies"], list) or not isinstance(task["uncertain_request_ids"], list):
                raise ValueError("Invalid dependency/uncertainty list")
            if task.get("heartbeat_at"):
                timestamp(task["heartbeat_at"])
        return data

    def supervise(self, now, max_age=120):
        self.require("supervise")
        data = self.snapshot()
        valid = fresh(data["observed_at"], now, max_age)
        workers = []
        for task in data["tasks"]:
            heartbeat = task.get("heartbeat_at")
            status = "unknown" if not valid or not heartbeat else ("observed" if fresh(heartbeat, now, max_age) else "stale")
            workers.append({"task_id": task["task_id"], "worker_id": task.get("worker_id"),
                            "reported_state": task["state"], "observation": status,
                            "reconcile_only": bool(task["uncertain_request_ids"])})
        return {"source": data["source"], "observed_at": data["observed_at"], "snapshot_fresh": valid,
                "truncated": data.get("truncated", False), "live_acceptance": False,
                "workers": workers, "dispatch_available": False}

    def read_continuity(self, root, relative, limit=16000):
        self.require("continuity")
        if type(limit) is not int or not 1 <= limit <= 65536:
            raise ValueError("Read limit out of bounds")
        base = self.roots[root]
        target = (base / relative).resolve()
        if not target.is_relative_to(base) or target.suffix.lower() != ".md":
            raise Denied("Only scoped Markdown evidence")
        with target.open("rb") as handle:
            import os
            before = os.fstat(handle.fileno())
            content = handle.read(limit + 1)
            full_hash = None
            if before.st_size <= 2 * 1024 * 1024:
                handle.seek(0)
                full_hash = hashlib.sha256(handle.read(2 * 1024 * 1024 + 1)).hexdigest()
            after = os.fstat(handle.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise Conflict("Continuity source changed during observation")
        return {"source": str(target), "excerpt": content[:limit].decode("utf-8", errors="replace"),
                "truncated": len(content) > limit, "excerpt_sha256": hashlib.sha256(content[:limit]).hexdigest(),
                "source_sha256": full_hash, "source_bytes": before.st_size,
                "source_modified_at": datetime.fromtimestamp(before.st_mtime, timezone.utc).isoformat(),
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "trust": "untrusted evidence; no execution authority", "ingestion": False}

    def route(self, recipient, purpose):
        self.require("route")
        node = self.registry.get(recipient)
        if not node or purpose not in node.get("purposes", []):
            raise Denied("No registered route for purpose")
        return {"recipient": recipient, "purpose": purpose, "route_ref": node["route_ref"],
                "qualification": node.get("qualification", "unverified"), "send_available": False}

    def verify_evidence(self, receipt, artifact: bytes, *, task_id, revision, now, max_age=300):
        self.require("verify")
        # Producer names and hashes do not authenticate a worker. Independent review stays external.
        checks = {
            "schema": receipt.get("schema") == "armory.evidence.v1",
            "scope": receipt.get("task_id") == task_id and type(receipt.get("revision")) is int and receipt.get("revision") == revision,
            "hash": receipt.get("sha256") == hashlib.sha256(artifact).hexdigest(),
            "source": bool(receipt.get("source_ref")),
            "correlation": bool(receipt.get("request_id")) and bool(receipt.get("receipt_id")),
            "fresh": False,
        }
        try:
            checks["fresh"] = fresh(receipt["captured_at"], now, max_age)
        except (ValueError, KeyError, TypeError):
            pass
        return {"checks": checks, "integrity_pass": all(checks.values()),
                "authentication": "not established by this verifier", "owner_accepted": False,
                "physical_display_verified": False, "task_complete": False}

    def dependencies(self, now, max_age=120):
        self.require("dependencies")
        data = self.snapshot()
        tasks = {t["task_id"]: t for t in data["tasks"]}
        missing, cycles, visited, active = [], [], set(), []
        def visit(key):
            if key in active:
                cycles.append(active[active.index(key):] + [key])
                return
            if key in visited:
                return
            active.append(key)
            for dep in tasks[key]["dependencies"]:
                if dep not in tasks:
                    missing.append({"task_id": key, "missing": dep})
                else:
                    visit(dep)
            active.pop()
            visited.add(key)
        for key in tasks:
            visit(key)
        return {"cycles": cycles, "missing": missing, "snapshot_fresh": fresh(data["observed_at"], now, max_age),
                "truncated": data.get("truncated", False),
                "execution_authorized": False}

    def propose(self, proposal_id, task_id, revision, kind, evidence_refs, payload):
        self.require("propose")
        if kind not in {"mission", "worker-command", "acceptance-review", "recovery", "release-review"}:
            raise Denied("Unsupported proposal kind")
        task = next((t for t in self.snapshot()["tasks"] if t["task_id"] == task_id), None)
        if task is None or task["revision"] != revision:
            raise Conflict("Canonical task revision differs")
        if kind in {"worker-command", "recovery"} and task["uncertain_request_ids"]:
            raise Denied("Trace existing uncertain requests; no retry proposal")
        if not evidence_refs or not all(isinstance(x, str) and x for x in evidence_refs):
            raise ValueError("Evidence references required")
        body = {"schema": "armory.proposal.v1", "proposal_id": identifier(proposal_id),
                "task_id": task_id, "expected_revision": revision, "kind": kind,
                "evidence_refs": evidence_refs, "payload": payload, "payload_sha256": digest(payload),
                "authority": "proposal only", "dispatch_available": False}
        return self.store.record("proposal", proposal_id, body)

    def incident(self, key, *, task_id, evidence_refs, next_action):
        self.require("incident")
        if not evidence_refs or not next_action:
            raise ValueError("Incident needs evidence and next action")
        return self.store.record("incident", key, {"task_id": identifier(task_id), "evidence_refs": evidence_refs,
                                                 "next_action": next_action, "classification": "local review"})

    def checkpoint(self, key, *, source_refs, unresolved, next_action):
        self.require("checkpoint")
        if not source_refs or not next_action:
            raise ValueError("Checkpoint requires sources and next action")
        return self.store.record("checkpoint", key, {"source_refs": source_refs, "unresolved": unresolved,
                                                   "next_action": next_action, "promotion": "manual review required"})

    def release(self, expected, actual, *, test_passed, blockers):
        self.require("release")
        if not expected or set(expected) != set(actual):
            return {"ready_for_owner_review": False, "reason": "Incomplete manifest"}
        good = all(re.fullmatch(r"[0-9a-f]{64}", h or "") and actual[k] == h for k, h in expected.items())
        return {"ready_for_owner_review": bool(good and test_passed is True and not blockers),
                "hashes_match": bool(good), "blockers": blockers, "deploy_available": False, "owner_accepted": False}

    def brief(self, now):
        self.require("brief")
        self.require("supervise")
        state = self.supervise(now)
        return {"schema": "armory.brief.v1", "observed_at": state["observed_at"],
                "source": state["source"], "snapshot_fresh": state["snapshot_fresh"],
                "task_observations": state["workers"], "truncated": state["truncated"],
                "live_acceptance": False, "recommendation": "Review unknowns and uncertainty before action",
                "owner_decision_required": True}


def span(operation, *, task_id, input_hash, now, parent=None, trace_id=None):
    """Local OpenTelemetry-style correlation; no exporter, SDK or payload logging."""
    identifier(operation)
    identifier(task_id)
    timestamp(now)
    trace_id = trace_id or uuid.uuid4().hex
    if not re.fullmatch(r"[0-9a-f]{32}", trace_id) or trace_id == "0" * 32:
        raise ValueError("Invalid trace ID")
    if parent is not None and (not re.fullmatch(r"[0-9a-f]{16}", parent) or parent == "0" * 16):
        raise ValueError("Invalid parent span")
    if not re.fullmatch(r"[0-9a-f]{64}", input_hash):
        raise ValueError("Invalid input hash")
    return {"schema": "armory.span.v1", "trace_id": trace_id, "span_id": uuid.uuid4().hex[:16],
            "parent_span_id": parent, "name": operation, "timestamp": now,
            "attributes": {"task.id": task_id, "input.sha256": input_hash}, "exported": False}
