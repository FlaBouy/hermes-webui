"""Standalone, synthetic-adapter Daily Brief proposal. No I/O or dispatch wiring.

Adapters must be passive async readers. This module has no provider clients,
filesystem persistence, model calls, session mutation, or delivery operations.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/Chicago")
COLLECTION_SECONDS = 900
SECTIONS = ("commitments", "changes", "weather", "owner_feeds",
            "projects_gui", "plan_together", "coverage")
STATES = {"verified", "stale", "unavailable", "restricted"}
KINDS = {"fact", "inference", "proposal"}


def utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return value.astimezone(timezone.utc)


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class Clock:
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    monotonic: Callable[[], float] = time.monotonic


@dataclass(frozen=True)
class SourceSpec:
    name: str
    section: str
    reader: Callable[[], Awaitable[dict]] | None = None
    max_age_seconds: int = 3600
    restricted: bool = False
    owner_summary_admitted: bool = False

    def __post_init__(self):
        if not self.name or self.section not in SECTIONS or self.max_age_seconds < 0:
            raise ValueError("invalid source specification")


@dataclass(frozen=True)
class SourceRevision:
    name: str
    section: str
    state: str
    revision: str | None
    observed_at: str | None
    fetched_at: str | None
    coverage_json: str
    rows_json: str
    evidence_hash: str
    gap: str | None


@dataclass(frozen=True)
class Snapshot:
    run_id: str
    local_date: str
    started_at: str
    evidence_cutoff: str
    collection_deadline: str
    presentation_revision: str
    sources: tuple[SourceRevision, ...]
    presentation_json: str


@dataclass(frozen=True)
class Receipt:
    message_id: str
    run_id: str
    accepted: bool
    execution: str = "not_started"
    functional_verification: str = "unverified"


def _hal_owner_summary_payload(payload: object) -> bool:
    if not isinstance(payload, dict) or payload.get("observation_kind") != "source":
        return False
    from .pa_oura_summary_contract import valid_summary
    return valid_summary(payload.get("coverage"), payload.get("rows"))


def gap_source(spec: SourceSpec, reason: str, state: str = "unavailable") -> SourceRevision:
    # Restricted payloads are never read, hashed, cached, or included in evidence.
    body = {"name": spec.name, "state": state, "gap": reason}
    return SourceRevision(spec.name, spec.section, state, None, None, None,
                          canonical({"complete": False}), "[]",
                          hashlib.sha256(canonical(body).encode()).hexdigest(), reason)


def normalize(spec: SourceSpec, payload: dict, fetched: datetime,
              cutoff: datetime) -> SourceRevision:
    if spec.restricted:
        return gap_source(spec, "glass_only", "restricted")
    if spec.name.casefold() == "oura":
        if not spec.owner_summary_admitted or not _hal_owner_summary_payload(payload):
            return gap_source(spec, "glass_only", "restricted")
    if not isinstance(payload, dict):
        raise ValueError("invalid payload")
    state = payload.get("state")
    if state not in STATES:
        raise ValueError("invalid availability")
    if state == "restricted":
        return gap_source(spec, "restricted", "restricted")
    if state == "unavailable":
        reasons={"source_refresh_unavailable","no_current_digest","known_message_unavailable",
                 "sender_authentication_unavailable","normalization_unavailable",
                 "public_source_read_or_schema_failed","existing_calendar_read_or_identity_failed",
                 "true_spot_instrument_unit_original_quote_clock_unqualified",
                 "communications_read_contract_unqualified",
                 "subscription_account_renewal_read_contract_unqualified",
                 "governed_firecrawl_publisher_clock_contract_unqualified",
                 "public_news_feed_read_or_publication_clock_unqualified"}
        reason=payload.get("reason")
        return gap_source(spec, reason if reason in reasons else "source_unavailable")
    revision = payload.get("revision")
    if not isinstance(revision, str) or not revision:
        raise ValueError("source revision required")
    observed = utc(payload["observed_at"])
    fetched = utc(fetched)
    if observed > fetched or fetched > cutoff:
        raise ValueError("future or late evidence")
    coverage = payload.get("coverage")
    if not isinstance(coverage, dict) or not isinstance(coverage.get("complete"), bool):
        raise ValueError("coverage completeness required")
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ValueError("rows required")
    ids = set()
    frozen_rows = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid row")
        sid = row.get("source_id")
        if not isinstance(sid, str) or not sid or sid in ids:
            raise ValueError("unique stable source ID required")
        ids.add(sid)
        if row.get("kind") not in KINDS or not isinstance(row.get("text"), str):
            raise ValueError("typed statement required")
        # Explicitly separate evidence claims from accepted/executed/verified work.
        if row.get("execution", "unknown") not in {"unknown", "not_started", "running", "complete"}:
            raise ValueError("invalid execution evidence")
        if row.get("functional_verification", "unverified") not in {"unverified", "verified", "failed"}:
            raise ValueError("invalid verification evidence")
        frozen_rows.append(dict(row))
    if state == "verified" and (fetched - observed).total_seconds() > spec.max_age_seconds:
        state = "stale"
    rows_json = canonical(sorted(frozen_rows, key=lambda row: row["source_id"]))
    coverage_json = canonical(coverage)
    evidence = canonical({"revision": revision, "observed_at": observed.isoformat(),
                          "coverage": coverage, "rows": json.loads(rows_json)})
    return SourceRevision(spec.name, spec.section, state, revision, observed.isoformat(),
                          fetched.isoformat(), coverage_json, rows_json,
                          hashlib.sha256(evidence.encode()).hexdigest(),
                          None if coverage["complete"] else "partial_coverage")


class BriefBuilder:
    """In-memory day/message dedup. Durable storage belongs to later integration.

    A retry returns the original snapshot, even when sources changed. Explicit
    future update revisions require a separate reviewed integration contract.
    """
    def __init__(self, clock: Clock = Clock()):
        self.clock = clock
        self._days: dict[str, Snapshot] = {}
        self._messages: dict[str, Receipt] = {}
        self._lock = asyncio.Lock()

    async def build(self, message_id: str, specs: tuple[SourceSpec, ...],
                    last_known: tuple[SourceRevision, ...] = ()) -> tuple[Snapshot, Receipt]:
        if not isinstance(message_id, str) or not message_id:
            raise ValueError("message ID required")
        async with self._lock:
            start = utc(self.clock.now())
            day = start.astimezone(ZONE).date().isoformat()
            prior = self._messages.get(message_id)
            if prior:
                snapshot = next(s for s in self._days.values() if s.run_id == prior.run_id)
                return snapshot, prior
            if day in self._days:
                snapshot = self._days[day]
                receipt = Receipt(message_id, snapshot.run_id, True, "complete", "unverified")
                self._messages[message_id] = receipt
                return snapshot, receipt
            names = [s.name.casefold() for s in specs]
            if len(names) != len(set(names)):
                raise ValueError("duplicate sources")
            deadline = start + timedelta(seconds=COLLECTION_SECONDS)
            mono_deadline = self.clock.monotonic() + COLLECTION_SECONDS
            result: dict[str, SourceRevision] = {}
            old = {s.name: s for s in last_known}

            async def collect(spec: SourceSpec):
                if spec.restricted:
                    return gap_source(spec, "glass_only", "restricted")
                if spec.name.casefold() == "oura":
                    if not spec.owner_summary_admitted or spec.reader is None:
                        return gap_source(spec, "glass_only", "restricted")
                if spec.reader is None:
                    return gap_source(spec, "adapter_unavailable")
                try:
                    raw = await spec.reader()
                    fetched = utc(self.clock.now())
                    if fetched > deadline or self.clock.monotonic() > mono_deadline:
                        return gap_source(spec, "late_response")
                    return normalize(spec, raw, fetched, deadline)
                except Exception:
                    # Never include exception strings or malformed payload excerpts.
                    return gap_source(spec, "malformed_or_failed")

            tasks = {asyncio.create_task(collect(s)): s for s in specs}
            remaining = max(0.0, mono_deadline - self.clock.monotonic())
            done, pending = await asyncio.wait(tasks, timeout=remaining) if tasks else (set(), set())
            for task in done:
                spec = tasks[task]
                result[spec.name] = (gap_source(spec, "source_cancelled")
                                     if task.cancelled() else task.result())
            for task in pending:
                spec = tasks[task]
                task.cancel()
                result[spec.name] = gap_source(spec, "collection_deadline")
            # Do not await uncooperative cancellation; late results cannot mutate snapshot.
            for spec in specs:
                source = result[spec.name]
                previous = old.get(spec.name)
                if (source.state == "unavailable" and previous and previous.state in {"verified", "stale"}
                        and previous.section == spec.section and spec.name.casefold() != "oura"
                        and not spec.restricted):
                    source = SourceRevision(previous.name, previous.section, "stale", previous.revision,
                                            previous.observed_at, previous.fetched_at, previous.coverage_json,
                                            previous.rows_json, previous.evidence_hash, source.gap)
                result[spec.name] = source
            sources = tuple(sorted(result.values(), key=lambda s: s.name))
            cutoff = min(utc(self.clock.now()), deadline)
            sections = {section: {"sources": [], "gap": "no_qualified_source"} for section in SECTIONS}
            for source in sources:
                sections[source.section]["sources"].append({
                    "source": source.name, "state": source.state, "revision": source.revision,
                    "observed_at": source.observed_at, "fetched_at": source.fetched_at,
                    "coverage": json.loads(source.coverage_json), "gap": source.gap,
                    "evidence_hash": source.evidence_hash, "rows": json.loads(source.rows_json)})
                sections[source.section]["gap"] = None
            sections["coverage"] = {"sources": [{"source": s.name, "state": s.state,
                                                   "gap": s.gap} for s in sources],
                                    "gap": None if sources else "no_qualified_source"}
            presentation = canonical({"local_date": day, "timezone": ZONE.key, "sections": sections})
            presentation_revision = hashlib.sha256(presentation.encode()).hexdigest()
            snapshot = Snapshot("daily-brief:" + day, day, start.isoformat(), cutoff.isoformat(),
                                deadline.isoformat(), presentation_revision, sources, presentation)
            receipt = Receipt(message_id, snapshot.run_id, True, "complete", "unverified")
            self._days[day] = snapshot
            self._messages[message_id] = receipt
            return snapshot, receipt
