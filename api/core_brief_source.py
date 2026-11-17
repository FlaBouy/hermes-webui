"""Current Brief source contract; no source I/O before retained Core permission.

The constructor only describes existing server-owned recipes. The source phase
must reserve this request in the native journal before calling read().
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import uuid
from dataclasses import asdict
from datetime import date, datetime, timezone

from api.pa_daily_brief import (
    BriefBuilder,
    Clock,
    SourceSpec,
    canonical,
    gap_source,
    ZONE,
)
from api.core_source_contract import canonical_hash, canonical_json

SOURCE_SECTIONS = {
    "planner": "commitments",
    "calendar": "commitments",
    "mail": "changes",
    "weather": "weather",
    "weather_alerts": "weather",
    "projects_gui": "projects_gui",
    "football": "owner_feeds",
    "silver": "owner_feeds",
    "news": "owner_feeds",
    "phone": "owner_feeds",
    "subscriptions": "owner_feeds",
    "oura": "owner_feeds",
    "media": "owner_feeds",
}
SOURCE_NAMES = sorted(SOURCE_SECTIONS)
from .pa_oura_summary_contract import CONTRACT as OURA_SUMMARY_CONTRACT, valid_summary

LEGACY_SOURCE_CONTRACTS = [
    {"source_id": name, "contract_revision": "brief-current-v1"} for name in SOURCE_NAMES
]
PRE_YOUTUBE_SOURCE_CONTRACTS = [
    {"source_id": name, "contract_revision": OURA_SUMMARY_CONTRACT if name == "oura" else "brief-current-v1"}
    for name in SOURCE_NAMES
]
SOURCE_CONTRACTS = [dict(item, contract_revision='brief-youtube-subscriptions-v1') if item['source_id'] == 'media' else dict(item) for item in PRE_YOUTUBE_SOURCE_CONTRACTS]
ACCEPTED_SOURCE_CONTRACTS = (SOURCE_CONTRACTS, PRE_YOUTUBE_SOURCE_CONTRACTS, LEGACY_SOURCE_CONTRACTS)

ROW_KEYS = {
    "name",
    "section",
    "state",
    "revision",
    "observed_at",
    "fetched_at",
    "coverage_json",
    "rows_json",
    "evidence_hash",
    "gap",
}
PACKET_KEYS = {
    "schema",
    "namespace",
    "profile",
    "session_id",
    "request_id",
    "operation_id",
    "refresh_id",
    "local_date",
    "timezone",
    "source_observed_at",
    "source_revision",
    "complete",
    "rows",
    "gaps",
    "owner_approval_coverage",
}
REQUEST_KEYS = {
    "request_id",
    "session_id",
    "profile",
    "namespace",
    "operation_id",
    "operation",
    "refresh_id",
    "local_date",
    "timezone",
    "source_contracts",
}


def require(condition, reason):
    if not condition:
        raise ValueError("brief_" + reason)


def valid_uuid(value):
    try:
        ident = uuid.UUID(value)
        return (
            isinstance(value, str)
            and str(ident) == value
            and ident.version in {1, 2, 3, 4, 5}
        )
    except (ValueError, TypeError, AttributeError):
        return False


def valid_day(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def source_clock(value):
    require(isinstance(value, str) and len(value) <= 80, "clock_shape")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(
        parsed.tzinfo is not None and parsed.utcoffset() is not None, "clock_timezone"
    )
    return parsed


def describe_brief_capability(profile, session_id):
    require(
        profile == "biggy" and isinstance(session_id, str) and bool(session_id),
        "profile_binding",
    )
    return {
        "namespace": "daily_brief",
        "profile": profile,
        "session_id": session_id,
        "qualified": True,
        "description": "Existing Daily Brief source recipes; current refresh under retained Core authority",
        "operations": ["current_refresh"],
        "revision_field": "source_revision",
        "provenance_fields": ["source_observed_at", "local_date", "refresh_id"],
        "owner_approval_coverage": "not_an_approval_queue",
        "source_contracts": copy.deepcopy(SOURCE_CONTRACTS),
        "timezone": "America/Chicago",
    }


def validate_brief_capability(cap):
    expected = (
        describe_brief_capability(cap.get("profile"), cap.get("session_id"))
        if isinstance(cap, dict)
        else {}
    )
    require(isinstance(cap, dict) and set(cap) == set(expected), "capability_shape")
    require(cap.get("qualified") is True, "capability_qualified_boolean")
    require(
        isinstance(cap["description"], str) and 0 < len(cap["description"]) <= 4000,
        "capability_description",
    )
    require(
        all(cap[k] == v for k, v in expected.items() if k not in {"description", "source_contracts"}),
        "capability_binding",
    )
    require(cap["source_contracts"] in ACCEPTED_SOURCE_CONTRACTS, "capability_contracts")
    return copy.deepcopy(cap)


def validate_brief_selection(value):
    require(
        isinstance(value, dict)
        and set(value) == {"namespace", "request_id", "refresh_id", "local_date"},
        "selection_shape",
    )
    require(
        value["namespace"] == "daily_brief"
        and valid_uuid(value["request_id"])
        and value["refresh_id"] == value["request_id"]
        and valid_day(value["local_date"]),
        "selection_binding",
    )
    return copy.deepcopy(value)


def validate_brief_source_request(request, caps, plan, binding, operation_id):
    require(isinstance(request, dict) and set(request) == REQUEST_KEYS, "request_shape")
    require(isinstance(caps, list), "capabilities_shape")
    matches = [
        c for c in caps if isinstance(c, dict) and c.get("namespace") == "daily_brief"
    ]
    require(len(matches) == 1, "capability_unique")
    cap = validate_brief_capability(matches[0])
    selection = validate_brief_selection(plan.get("record_read"))
    require(plan.get("allowed_read_tools") == ["records_read"], "selection_tools")
    require(
        cap["session_id"] == binding["session_id"]
        and hashlib.sha256(
            (cap["profile"] + ":" + cap["session_id"]).encode()
        ).hexdigest()
        == binding["conversation_scope_hash"],
        "request_scope",
    )
    expected = {
        **selection,
        "profile": cap["profile"],
        "session_id": cap["session_id"],
        "operation_id": operation_id,
        "operation": "current_refresh",
        "timezone": cap["timezone"],
        "source_contracts": cap["source_contracts"],
    }
    require(
        request == expected and request["request_id"] == binding["request_id"],
        "request_binding",
    )
    return copy.deepcopy(request)


def _row_hash(row, coverage, rows):
    if row["state"] in {"unavailable", "restricted", "policy_deferred"}:
        body = {"gap": row["gap"], "name": row["name"], "state": row["state"]}
    else:
        body = {
            "coverage": coverage,
            "observed_at": row["observed_at"],
            "revision": row["revision"],
            "rows": rows,
        }
    return hashlib.sha256(canonical(body).encode()).hexdigest()


def validate_brief_packet(packet, request):
    require(
        isinstance(packet, dict)
        and set(packet) == PACKET_KEYS
        and packet["schema"] == "core.daily-brief-read.v1",
        "packet_shape",
    )
    require(isinstance(request, dict) and set(request) == REQUEST_KEYS, "request_shape")
    require(
        all(
            packet[k] == request[k]
            for k in [
                "namespace",
                "profile",
                "session_id",
                "request_id",
                "operation_id",
                "refresh_id",
                "local_date",
                "timezone",
            ]
        ),
        "packet_binding",
    )
    require(len(canonical_json(packet).encode()) <= 2097152, "packet_limit")
    boundary = source_clock(packet["source_observed_at"])
    require(
        packet["owner_approval_coverage"] == "not_an_approval_queue"
        and type(packet["complete"]) is bool
        and isinstance(packet["rows"], list)
        and len(packet["rows"]) == 13,
        "packet_coverage",
    )
    gaps = []
    seen = set()
    for row in packet["rows"]:
        require(
            isinstance(row, dict)
            and set(row) == ROW_KEYS
            and row["name"] in SOURCE_NAMES
            and row["name"] not in seen
            and row["section"] == SOURCE_SECTIONS[row["name"]],
            "row_shape",
        )
        seen.add(row["name"])
        require(
            row["state"]
            in {"verified", "stale", "unavailable", "restricted", "policy_deferred"},
            "row_state",
        )
        require(
            row["gap"] is None
            or isinstance(row["gap"], str)
            and 0 < len(row["gap"]) <= 200,
            "row_gap",
        )
        require(
            isinstance(row["coverage_json"], str) and isinstance(row["rows_json"], str),
            "row_json_shape",
        )
        coverage = json.loads(row["coverage_json"])
        rows = json.loads(row["rows_json"])
        require(
            isinstance(coverage, dict)
            and type(coverage.get("complete")) is bool
            and isinstance(rows, list),
            "row_coverage",
        )
        require(
            canonical(coverage) == row["coverage_json"]
            and canonical(rows) == row["rows_json"],
            "row_canonical",
        )
        if row["name"] == "oura":
            summary_admitted = request.get("source_contracts") in (SOURCE_CONTRACTS, PRE_YOUTUBE_SOURCE_CONTRACTS)
            if row["state"] in {"verified", "stale"}:
                require(summary_admitted and valid_summary(coverage, rows), "oura_summary_contract")
                require(coverage["cache_observed_at"] == row["observed_at"], "oura_cache_clock")
            else:
                require(row["state"] == "restricted", "oura_policy_state")
        elif row["name"] == "media":
            if request.get("source_contracts") != SOURCE_CONTRACTS:
                require(row["state"] == "policy_deferred", "policy_state")
            else:
                require(row["state"] in {"verified", "stale", "unavailable"}, "media_state")
                if row["state"] in {"verified", "stale"}:
                    from .pa_brief_youtube import valid_media
                    require(valid_media(coverage, rows), "media_contract")
                    require(coverage["observed_at"] == row["observed_at"], "media_clock")
        else:
            require(
                row["state"] not in {"restricted", "policy_deferred"},
                "policy_exemption",
            )
        if row["state"] in {"unavailable", "restricted", "policy_deferred"}:
            require(
                row["revision"] is None
                and row["observed_at"] is None
                and row["fetched_at"] is None
                and row["rows_json"] == "[]"
                and coverage["complete"] is False
                and row["gap"] is not None,
                "gap_payload",
            )
        else:
            require(
                isinstance(row["revision"], str) and bool(row["revision"]),
                "row_revision",
            )
            require(
                source_clock(row["observed_at"])
                <= source_clock(row["fetched_at"])
                <= boundary,
                "row_clock",
            )
            ids = set()
            for value in rows:
                require(
                    isinstance(value, dict)
                    and isinstance(value.get("source_id"), str)
                    and bool(value["source_id"])
                    and value["source_id"] not in ids
                    and value.get("kind") in {"fact", "inference", "proposal"}
                    and isinstance(value.get("text"), str),
                    "statement",
                )
                require(
                    value.get("execution", "unknown")
                    in {"unknown", "not_started", "running", "complete"}
                    and value.get("functional_verification", "unverified")
                    in {"unverified", "verified", "failed"},
                    "statement_status",
                )
                ids.add(value["source_id"])
            require(
                row["gap"] == (None if coverage["complete"] else "partial_coverage"),
                "coverage_gap",
            )
        require(row["evidence_hash"] == _row_hash(row, coverage, rows), "row_hash")
        if (row["name"] != "media" or request.get("source_contracts") == SOURCE_CONTRACTS) and not (row["name"] == "oura" and row["state"] == "restricted") and (
            row["state"] != "verified" or coverage["complete"] is not True
        ):
            gaps.append(row["name"] + ":" + (row["gap"] or row["state"]))
    require(
        packet["gaps"] == sorted(gaps) and packet["complete"] == (not gaps),
        "completeness",
    )
    require(
        packet["source_revision"] == canonical_hash(packet["rows"]), "source_revision"
    )
    return copy.deepcopy(packet)


def brief_citations(packet, supplied=None):
    references = [
        {
            "kind": "brief_source",
            "source_id": r["name"],
            "source_revision": r["revision"],
            "source_observed_at": r["observed_at"],
            "refresh_id": packet["refresh_id"],
        }
        for r in packet["rows"]
        if r["state"] in {"verified", "stale"}
    ]
    if supplied is None:
        return references
    require(
        isinstance(supplied, list)
        and all(c in references for c in supplied)
        and len({canonical_json(c) for c in supplied}) == len(supplied),
        "citations",
    )
    return copy.deepcopy(supplied)


async def read_current_brief(
    request,
    *,
    profile,
    session_id,
    config,
    adapter_factory,
    verify_disposition,
    clock=Clock(),
):
    """The retained exact source request must exist before factory/client creation."""
    require(
        request.get("namespace") == "daily_brief"
        and request.get("profile") == profile == "biggy"
        and request.get("session_id") == session_id
        and request.get("operation") == "current_refresh"
        and request.get("source_contracts") in ACCEPTED_SOURCE_CONTRACTS
        and request.get("timezone") == "America/Chicago"
        and valid_uuid(request.get("request_id"))
        and request.get("refresh_id") == request["request_id"],
        "read_binding",
    )
    require(
        callable(verify_disposition)
        and verify_disposition(copy.deepcopy(request)) is True,
        "disposition_unverified",
    )
    require(
        request["local_date"] == clock.now().astimezone(ZONE).date().isoformat(),
        "refresh_day_changed",
    )
    require(callable(adapter_factory), "factory_missing")
    adapters = tuple(
        adapter_factory(config)
    )  # This line may read local stores: AFTER retained Core guard.
    specs = {}
    seen_adapters = set()
    for adapter in adapters:
        name = (
            adapter.name.casefold()
            if isinstance(adapter, SourceSpec)
            else adapter.source_id
        )
        require(name in SOURCE_NAMES and name not in seen_adapters, "adapter_identity")
        seen_adapters.add(name)
        if name == "media" and request.get("source_contracts") != SOURCE_CONTRACTS:
            continue  # Preserve old receipts and their original deferred policy.
        if isinstance(adapter, SourceSpec):
            require(
                adapter.section == SOURCE_SECTIONS[name] and adapter.name == name,
                "adapter_section",
            )
            spec = adapter
        else:
            require(adapter.profile == profile, "adapter_profile")
            spec = adapter.source_spec()
        specs[name] = spec
    for name in SOURCE_NAMES:
        if name not in specs:
            specs[name] = SourceSpec(name, SOURCE_SECTIONS[name], None, restricted=False)
    snapshot, _ = await BriefBuilder(clock).build(
        request["refresh_id"], tuple(specs[n] for n in SOURCE_NAMES)
    )
    require(snapshot.local_date == request["local_date"], "refresh_day_changed")
    rows = [asdict(source) for source in snapshot.sources]
    for index, row in enumerate(rows):
        if row["name"] == "media" and request.get("source_contracts") != SOURCE_CONTRACTS:
            item = asdict(
                gap_source(
                    SourceSpec("media", SOURCE_SECTIONS["media"]), "policy_deferred"
                )
            )
            item["state"] = "policy_deferred"
            item["evidence_hash"] = _row_hash(item, {"complete": False}, [])
            rows[index] = item
    rows.sort(key=lambda row: row["name"])
    boundary = clock.now().astimezone(timezone.utc).isoformat()
    gaps = sorted(
        row["name"] + ":" + (row["gap"] or row["state"])
        for row in rows
        if (row["name"] != "media" or request.get("source_contracts") == SOURCE_CONTRACTS)
        and not (row["name"] == "oura" and row["state"] == "restricted")
        and (
            row["state"] != "verified"
            or json.loads(row["coverage_json"])["complete"] is not True
        )
    )
    packet = {
        k: request[k]
        for k in [
            "namespace",
            "profile",
            "session_id",
            "request_id",
            "operation_id",
            "refresh_id",
            "local_date",
            "timezone",
        ]
    }
    packet.update(
        schema="core.daily-brief-read.v1",
        source_observed_at=boundary,
        source_revision=canonical_hash(rows),
        complete=not gaps,
        rows=rows,
        gaps=gaps,
        owner_approval_coverage="not_an_approval_queue",
    )
    return validate_brief_packet(packet, request)


class RuntimeBriefSource:
    def __init__(self, session, config, adapter_factory):
        self.profile = str(session.profile).lower()
        self.session_id = session.session_id
        self.config = config
        self.adapter_factory = adapter_factory
        self.capability = describe_brief_capability(self.profile, self.session_id)

    def read(self, request, *, verify_disposition):
        return asyncio.run(
            read_current_brief(
                request,
                profile=self.profile,
                session_id=self.session_id,
                config=self.config,
                adapter_factory=lambda config: self.adapter_factory(
                    config,
                    source_request=copy.deepcopy(request),
                    verify_disposition=verify_disposition,
                ),
                verify_disposition=verify_disposition,
            )
        )
