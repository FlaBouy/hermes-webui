"""Read-only operational memory, with no dispatch, ingestion or promotion writer.

Registry metadata is supplied by the trusted coordinator, never by retrieved text.
All adapters are injected; none create a transport, task store or vector database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from itertools import islice
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path


class Status(StrEnum):
    CURRENT = "CURRENT"
    HISTORICAL = "HISTORICAL"
    SUPERSEDED = "SUPERSEDED"
    PROPOSED = "PROPOSED"
    UNKNOWN = "UNKNOWN"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)


def freshness(at, now, ttl):
    try:
        age = (timestamp(now) - timestamp(at)).total_seconds()
        return "FRESH" if 0 <= age <= ttl else ("FUTURE" if age < 0 else "STALE")
    except (ValueError, TypeError, AttributeError):
        return "UNKNOWN"


@dataclass(frozen=True)
class Source:
    id: str
    uri: str
    sha256: str
    source_at: str | None
    authority: str = "UNKNOWN"
    status: Status = Status.UNKNOWN
    scope: str = ""
    supersedes: tuple[str, ...] = ()
    ttl: int = 86400
    kind: str = "semantic"
    version: str | None = None
    approval_ref: str | None = None

    def __post_init__(self):
        if self.status not in Status or self.authority not in {
            "OWNER", "SOURCE_SYSTEM", "CURATED", "WORKER", "UNKNOWN"
        }:
            raise ValueError("invalid registry metadata")
        if not self.id or not self.uri or self.ttl < 0:
            raise ValueError("invalid source")


class FileReader:
    """Explicit local allowlist; never follows a path supplied by a RAG hit."""
    def __init__(self, paths):
        self.paths = {key: Path(path).resolve() for key, path in paths.items()}

    def __call__(self, source):
        path = Path(source.uri).resolve()
        if self.paths.get(source.id) != path:
            raise PermissionError("source not allowlisted")
        with path.open("rb") as handle:
            data = handle.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("source exceeds read bound")
        return data


class Broker:
    def __init__(self, sources, reader, *, retrieve=None, tasks=None):
        sources = tuple(sources)
        self.sources = {s.id: s for s in sources}
        if len(self.sources) != len(sources):
            raise ValueError("duplicate source id")
        self.reader, self.retrieve, self.tasks = reader, retrieve, tasks

    def lookup(self, source_id, now, start=1, end=25):
        if type(start) is not int or type(end) is not int or start < 1 or end < start or end-start > 199:
            return {"result": "INVALID_RANGE", "source_id": source_id}
        source = self.sources.get(source_id)
        if source is None:
            return {"result": "UNKNOWN_SOURCE", "source_id": source_id}
        try:
            data = self.reader(source)
            actual = hashlib.sha256(data).hexdigest()
            if actual != source.sha256:
                return {"result": "SOURCE_CHANGED", "source_id": source_id, "status": "UNKNOWN"}
            lines = data.decode("utf-8-sig").splitlines()
            if start > len(lines):
                return {"result": "INVALID_RANGE", "source_id": source_id}
            superseded_by = []
            for newer in self.sources.values():
                if (source.id in newer.supersedes and newer.scope == source.scope
                        and newer.authority == "OWNER" and newer.approval_ref
                        and newer.status == Status.CURRENT):
                    try:
                        if hashlib.sha256(self.reader(newer)).hexdigest() == newer.sha256:
                            superseded_by.append(newer.id)
                    except (OSError, ValueError, KeyError):
                        pass  # Missing/changed successor cannot silently hide canonical history.
            status = Status.SUPERSEDED if superseded_by else source.status
            age = freshness(source.source_at, now, source.ttl)
            return {"result": "OK", "citation": {"source_id": source.id, "uri": source.uri,
                    "sha256": actual, "lines": [start, min(end, len(lines))],
                    "source_at": source.source_at, "observed_at": now, "authority": source.authority,
                    "status": str(status), "scope": source.scope, "version": source.version,
                    "approval_ref": source.approval_ref, "superseded_by": superseded_by,
                    "freshness": age, "kind": source.kind},
                    "excerpt": "\n".join(lines[start-1:end]), "action_authority": False}
        except (OSError, ValueError, UnicodeError, KeyError):
            return {"result": "UNAVAILABLE", "source_id": source_id, "status": "UNKNOWN"}

    def search(self, query, now, limit=5):
        if not isinstance(query, str) or not query.strip() or len(query) > 1000 or not 1 <= limit <= 20:
            return {"result": "INVALID_QUERY", "hits": []}
        if self.retrieve is None:
            return {"result": "UNCONFIGURED", "hits": []}
        try:
            # Adapter returns source IDs and line ranges. Ignore all hit authority fields.
            hits = list(islice(self.retrieve(query, limit), limit))
            results = [self.lookup(h["source_id"], now, h.get("start", 1), h.get("end", 25)) for h in hits]
            return {"result": "OK" if results else "NOT_FOUND", "hits": results,
                    "conflicts": self.conflicts(results), "complete": False}
        except Exception:
            return {"result": "LOOKUP_FAILED", "hits": [], "complete": False}

    @staticmethod
    def conflicts(results):
        groups = {}
        for r in results:
            if r.get("result") == "OK" and r["citation"]["status"] == "CURRENT":
                groups.setdefault(r["citation"]["scope"], []).append(r)
        # Conservative conflict: distinct current bytes for same claim scope need review.
        return [{"scope": scope, "sources": [r["citation"]["source_id"] for r in rows],
                 "resolution": "OWNER_REVIEW_REQUIRED"}
                for scope, rows in groups.items() if scope and len({r["excerpt"] for r in rows}) > 1]

    def view(self, kind, now):
        if kind not in {"episodic", "semantic", "procedural", "decision"}:
            raise ValueError("unknown view")
        return [self.lookup(s.id, now) for s in self.sources.values() if s.kind == kind]

    def working(self, now, ttl=300):
        if self.tasks is None:
            return {"result": "UNAVAILABLE", "tasks": None, "complete": False}
        try:
            snapshot = self.tasks()
            if snapshot.get("schema") != "armory.lifecycle-view.v1" or not isinstance(snapshot.get("tasks"), list):
                raise ValueError("unsupported lifecycle schema")
            # Deep copy: consumers cannot mutate orchestrator state through the view.
            copied = json.loads(json.dumps(snapshot, allow_nan=False))
            return {"result": "OK", "snapshot": copied,
                    "freshness": freshness(snapshot.get("observed_at"), now, ttl),
                    "complete": not snapshot.get("truncated", True), "action_authority": False}
        except Exception:
            return {"result": "LOOKUP_FAILED", "tasks": None, "complete": False}


@dataclass(frozen=True)
class Candidate:
    id: str
    scope: str
    text: str
    evidence: tuple[str, ...]
    expected_revision: str
    supersedes: tuple[str, ...] = ()
    evidence_hashes: tuple[tuple[str, str], ...] = ()

    @property
    def fingerprint(self):
        return digest(asdict(self))


@dataclass(frozen=True)
class OwnerGrant:
    receipt_id: str
    candidate_digest: str
    scope: str
    revision: str
    expires_at: str
    issuer: str = "owner"
    revoked: bool = False


class OwnerApprovalGate:
    """Read-only receipt lookup from an independently authenticated owner service.

    lookup must be installed by the coordinator, not passed from worker/browser
    request data. No receipt creation or promotion consumption is exposed here.
    """
    def __init__(self, lookup):
        self.lookup = lookup

    def __call__(self, receipt_id, fingerprint, scope, revision, now):
        grant = self.lookup(receipt_id)
        return isinstance(grant, OwnerGrant) and grant.receipt_id == receipt_id and (
            grant.issuer == "owner" and not grant.revoked and grant.candidate_digest == fingerprint
            and grant.scope == scope and grant.revision == revision
            and timestamp(now) < timestamp(grant.expires_at))


def promotion_plan(candidate, broker, now, *, revision, approval=None, verify_owner=None):
    """Pure review pipeline. No writer exists; approval is checked through a trusted seam.

    Owner verifier must authenticate externally, bind digest/scope/revision/expiry,
    confirm exact supersession list and reject revoked/replayed grants. Never expose
    this callback or broker registry as request-configurable settings.
    """
    base = {"candidate_id": candidate.id, "digest": candidate.fingerprint,
            "stage": "CANDIDATE", "production_write": False}
    if (not candidate.scope or not candidate.text.strip() or not candidate.evidence
            or len(set(candidate.evidence)) != len(candidate.evidence)):
        return dict(base, reason="INVALID_CANDIDATE")
    evidence = [broker.lookup(s, now) for s in candidate.evidence]
    pins = dict(candidate.evidence_hashes)
    valid = all(e.get("result") == "OK" and e["citation"]["freshness"] == "FRESH"
                and e["citation"]["status"] == "CURRENT"
                and pins.get(e["citation"]["source_id"]) == e["citation"]["sha256"] for e in evidence)
    valid = valid and set(pins) == set(candidate.evidence) and len(pins) == len(candidate.evidence_hashes)
    if not valid or candidate.expected_revision != revision:
        return dict(base, reason="VALIDATION_FAILED")
    base["stage"] = "VALIDATED"
    scope_records = [broker.lookup(s.id, now) for s in broker.sources.values() if s.scope == candidate.scope]
    if broker.conflicts(evidence) or broker.conflicts(scope_records):
        return dict(base, reason="CONFLICT_REQUIRES_OWNER_RESOLUTION")
    if any(s not in broker.sources or broker.sources[s].scope != candidate.scope for s in candidate.supersedes):
        return dict(base, reason="INVALID_SUPERSESSION_SCOPE")
    base["stage"] = "AUTHORITY_CHECK"
    if approval is None or verify_owner is None:
        return dict(base, reason="OWNER_APPROVAL_REQUIRED")
    try:
        accepted = verify_owner(approval, candidate.fingerprint, candidate.scope, revision, now)
    except Exception:
        accepted = False
    if accepted is not True:
        return dict(base, reason="OWNER_APPROVAL_INVALID")
    return dict(base, stage="APPROVED_PLAN", reason="PROMOTION_WRITER_NOT_INSTALLED",
                expected_revision=revision, supersedes=list(candidate.supersedes))


def handoff(broker, now):
    """Small reproducible index; historical handoff remains untouched."""
    entries = [broker.lookup(s.id, now, 1, 5) for s in broker.sources.values()]
    return {"schema": "chief.memory-handoff.v1", "generated_at": now,
            "entries": [{"source_id": e.get("source_id", e.get("citation", {}).get("source_id")),
                         "result": e["result"], "citation": e.get("citation")} for e in entries],
            "working": broker.working(now), "action_authority": False,
            "historical_handoff_policy": "PRESERVE_ORIGINAL"}


def main():
    parser = argparse.ArgumentParser(description="Read an explicit local registry; print a compact index")
    parser.add_argument("registry")
    parser.add_argument("--now", required=True)
    args = parser.parse_args()
    timestamp(args.now)
    raw = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    sources = [Source(**dict(row, status=Status(row["status"]),
                            supersedes=tuple(row.get("supersedes", [])))) for row in raw]
    reader = FileReader({s.id: s.uri for s in sources})
    print(json.dumps(handoff(Broker(sources, reader), args.now), indent=2))


if __name__ == "__main__":
    main()
