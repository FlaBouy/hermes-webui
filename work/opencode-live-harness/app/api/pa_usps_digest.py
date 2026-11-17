"""Passive USPS digest classifier for existing normalized mail_thread text.

Pure supplied evidence only. No HTML/link/image fetch, mailbox operation,
provider/calendar/model call, persistence, scheduling or notification send.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime


@dataclass(frozen=True)
class DigestInput:
    profile: str
    message_id: str
    subject: str
    normalized_body: str
    rfc_date: str
    observed_at: str
    sender_qualified: bool
    body_truncated: bool = False
    digest_date: str | None = None  # explicit source date; never guessed from UTC


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _aware(value: str, *, rfc=False):
    result = parsedate_to_datetime(value) if rfc else datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("offset required")
    return result.astimezone(timezone.utc)


STATUSES = (
    (r"Awaiting\s+(?:From\s+)?Sender|USPS\s+Awaiting\s+Item|Pre[- ]Shipment\s+Info\s+Sent\s+to\s+USPS", "awaiting_sender"),
    (r"Out\s+for\s+Delivery", "out_for_delivery"),
    (r"Delivery\s+Exception|Delivery\s+Attempted", "delivery_exception"),
    (r"Available\s+for\s+Pickup", "available_for_pickup"),
    (r"In\s+Transit|Moving\s+Through\s+Network", "in_transit"),
    (r"(?<!not )\bDelivered\b", "delivered"),
)
TRACKING = re.compile(r"\bTracking\s*(?:Number|ID|#)?\s*:?\s*("
                      r"(?:\d[ \t-]*){20,34}|[A-Z]{2}\d{9}[A-Z]{2})(?![A-Z0-9])", re.I)
SENDER = re.compile(r"(?im)^\s*(?:From|Sender)\s*:\s*([^\n]{1,120})\s*$")
ETA = re.compile(r"(?im)^\s*(?:Expected\s+Delivery(?:\s+Date)?|ETA)\s*:\s*(\d{4}-\d{2}-\d{2})\s*$")
SCOPE = re.compile(r"(?im)^\s*(?:Expected\s+)?(Today|Tomorrow|\d{4}-\d{2}-\d{2})\s*:?\s*$")
COUNT = re.compile(r"\b(\d{1,4})\s+(Mailpieces?|Letters?|Packages?)\b", re.I)


def classify_digest(source: DigestInput) -> dict:
    result = {"schema": "usps-digest-v1", "profile": source.profile, "message_id": source.message_id,
              "source_id": f"gmail:{source.profile}:{source.message_id}", "source_digest_time": None,
              "source_observed_at": None, "digest_date": source.digest_date, "counts": [], "packages": [],
              "complete": False, "collection_success": False, "gaps": [], "revision": None,
              "global_clear": False, "routine_digest": True, "order_id": None, "project_id": None}
    if (source.sender_qualified is not True or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", source.profile)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", source.message_id)
            or not (re.search(r"\bInformed\s+Delivery\b", source.subject, re.I)
                    or (re.search(r"\bDaily\s+Digest\b", source.subject, re.I)
                        and isinstance(source.normalized_body, str)
                        and re.search(r"\bInformed\s+Delivery\b", source.normalized_body, re.I)))):
        result["gaps"] = ["unqualified_digest_source"]
        return result
    try:
        issued = _aware(source.rfc_date, rfc=True)
        observed = _aware(source.observed_at)
        if source.digest_date is not None and date.fromisoformat(source.digest_date).isoformat() != source.digest_date:
            raise ValueError("invalid source date")
    except (ValueError, TypeError, AttributeError, OverflowError):
        result["gaps"] = ["unqualified_source_date_or_offset"]
        return result
    if not isinstance(source.normalized_body, str) or len(source.normalized_body) > 100_000:
        result["gaps"] = ["body_limit_or_invalid"]
        return result
    result.update(source_digest_time=issued.isoformat(), source_observed_at=observed.isoformat(), collection_success=True)
    body = source.normalized_body.replace("\r\n", "\n").replace("\r", "\n")
    gaps = ["truncated_body"] if source.body_truncated else []
    # mail_thread has already stripped HTML. Raw tags are not parsed/followed.
    if re.search(r"<\s*/?\s*[A-Za-z][^>]*>", body):
        result["gaps"] = ["body_not_normalized"]
        result["collection_success"] = False
        return result
    # Collapsed HTML-to-text daily-digest layout. Header scopes describe digest
    # inventory, not delivery promises. Repeated bare IDs remain one package.
    flat_counts = None
    if re.search(r"Expected Today\s+\d+\s+item\(s\)", body, re.I):
        header = re.search(r"You have\s+(\d+)\s+mailpiece\(s\)\s+and\s+(\d+)\s+inbound package\(s\)", body, re.I)
        today = re.search(r"Expected Today\s+(\d+)\s+item\(s\)", body, re.I)
        future = re.search(r"Expected 1-2 Days\s+(\d+)\s+item\(s\)", body, re.I)
        awaiting = re.search(r"Awaiting From Sender\s+(\d+)\s+item\(s\)(.*?)(?:Outbound\s+\d+\s+item\(s\)|Informed Delivery\s*[®]?)", body, re.I | re.S)
        if not header or not today or not future or not awaiting:
            gaps.append('unqualified_collapsed_digest_layout')
            body = ''
        else:
            flat_counts = [
                {'scope': 'digest_inventory', 'kind': 'letters', 'count': int(header[1]), 'date': source.digest_date},
                {'scope': 'digest_package_list', 'kind': 'packages', 'count': int(header[2]), 'date': None},
                {'scope': 'today', 'kind': 'packages', 'count': int(today[1]), 'date': source.digest_date},
                {'scope': 'next_1_2_days', 'kind': 'packages', 'count': int(future[1]), 'date': None},
                {'scope': 'awaiting_sender', 'kind': 'packages', 'count': int(awaiting[1]), 'date': None},
            ]
            repeated_headers = re.findall(r"You have\s+(\d+)\s+mailpiece\(s\)\s+and\s+(\d+)\s+inbound package\(s\)", body, re.I)
            if len(set(repeated_headers)) > 1:
                gaps.append('conflicting_counts')
            section = awaiting[2]
            blocks = re.findall(r"FROM:\s*(.*?)(?=FROM:|$)", section, re.I | re.S)
            normalized = []
            for block in blocks:
                ids = re.findall(r"(?<!\d)\d{20,34}(?!\d)", block)
                label = re.split(r"\d{20,34}", block, maxsplit=1)[0].strip()
                if not ids or not label or len(label) > 120:
                    gaps.append('unqualified_collapsed_package_block')
                    continue
                for ident in ids:
                    normalized.append(f'From: {label}\nTracking Number: {ident}\nAwaiting From Sender')
            # Every bare ID must belong to a labelled block; unknown records
            # never disappear behind a seemingly complete header count.
            if len(re.findall(r"(?<!\d)\d{20,34}(?!\d)", section)) != sum(len(re.findall(r"\d{20,34}", b)) for b in blocks):
                gaps.append('unqualified_collapsed_tracking')
            body = '\n'.join(normalized)
    scopes = list(SCOPE.finditer(body))
    counts = {}
    for match in COUNT.finditer(body):
        before = [scope for scope in scopes if scope.start() < match.start()]
        scope = before[-1].group(1).lower() if before else "digest_unspecified"
        if scope not in ("today", "tomorrow", "digest_unspecified"):
            try:
                if date.fromisoformat(scope).isoformat() != scope:
                    raise ValueError("invalid date")
            except ValueError:
                gaps.append("unqualified_count_day")
                continue
        kind = "letters" if match.group(2).lower().startswith(("mailpiece", "letter")) else "packages"
        # USPS often puts today's letter count before a general tracked-package
        # list. Do not inherit that day's delivery claim across another count.
        if kind == "packages" and before and COUNT.search(body[before[-1].end():match.start()]):
            scope = "digest_package_list"
        counts.setdefault((scope, kind), set()).add(int(match.group(1)))
    for (scope, kind), values in sorted(counts.items()):
        if len(values) > 1:
            gaps.append("conflicting_counts")
        result["counts"].append({"scope": scope, "kind": kind, "count": next(iter(values)) if len(values) == 1 else None,
                                  "date": source.digest_date if scope == "today" else scope if re.fullmatch(r"\d{4}-\d{2}-\d{2}", scope) else None})
    if flat_counts is not None:
        result['counts'] = flat_counts
    matches = list(TRACKING.finditer(body))
    grouped = {}
    for index, match in enumerate(matches[:100]):
        ident = re.sub(r"[ \t-]", "", match.group(1)).upper()
        if not (re.fullmatch(r"\d{20,34}", ident) or re.fullmatch(r"[A-Z]{2}\d{9}[A-Z]{2}", ident)):
            gaps.append("invalid_tracking_id")
            continue
        previous_end = matches[index - 1].end() if index else 0
        next_start = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        # A labelled sender preceding this tracking marker is evidence, not an
        # inferred merchant/order/project association. Strip it from prior block.
        pre = body[previous_end:match.start()]
        senders = list(SENDER.finditer(pre))
        sender = senders[-1].group(1).strip() if senders else None
        segment = body[match.end():next_start]
        next_sender = SENDER.search(segment)
        if next_sender:
            segment = segment[:next_sender.start()]
        states = [(name, m.group(0).strip()) for pattern, name in STATUSES
                  for m in re.finditer(r"^\s*(?:" + pattern + r")\s*$", segment, re.I | re.M)]
        unique_states = {name for name, _ in states}
        status = next(iter(unique_states)) if len(unique_states) == 1 else "unknown"
        if len(unique_states) > 1:
            gaps.append("conflicting_package_status")
        if not unique_states:
            gaps.append("unrecognized_package_status")
        eta_values = set()
        for eta in ETA.finditer(segment):
            try:
                if date.fromisoformat(eta.group(1)).isoformat() != eta.group(1):
                    raise ValueError("invalid ETA")
                eta_values.add(eta.group(1))
            except ValueError:
                gaps.append("invalid_eta")
        if len(eta_values) > 1:
            gaps.append("conflicting_eta")
        record = {"tracking_id": ident, "source_id": f"usps:{source.profile}:{ident}", "sender_label": sender,
                  "status": status, "status_evidence": sorted(set(text for _, text in states)),
                  "eta_date": next(iter(eta_values)) if len(eta_values) == 1 else None,
                  "owner_received": None, "order_id": None, "project_id": None}
        grouped.setdefault(ident, []).append(record)
    if len(matches) > 100:
        gaps.append("tracking_limit")
    for ident, records in sorted(grouped.items()):
        meaningful = {(r["status"], r["eta_date"]) for r in records}
        row = copy.deepcopy(records[0])
        if len(meaningful) > 1:
            row.update(status="unknown", eta_date=None)
            gaps.append("conflicting_duplicate_tracking")
        row["status_evidence"] = sorted({value for r in records for value in r["status_evidence"]})
        labels = {r["sender_label"] for r in records if r["sender_label"]}
        row["sender_label"] = next(iter(labels)) if len(labels) == 1 else None
        if len(labels) > 1:
            gaps.append("conflicting_sender_labels")
        result["packages"].append(row)
    reported = [r["count"] for r in result["counts"] if r["kind"] == "packages" and r["count"] is not None]
    if reported and max(reported) > len(result["packages"]):
        gaps.append("package_details_incomplete")
    if flat_counts is not None and sum(p['status'] == 'awaiting_sender' for p in result['packages']) != int(awaiting[1]):
        gaps.append('awaiting_sender_details_mismatch')
    if not result["counts"] and not result["packages"]:
        gaps.append("unrecognized_digest_layout")
    result["gaps"] = sorted(set(gaps))
    result["complete"] = not gaps
    result["revision"] = _hash({"date": source.digest_date, "counts": result["counts"], "packages": result["packages"]})
    return result


def changes_only(current: dict, previous_state: dict | None = None) -> dict:
    """Pure changes/proposed receipt state; existing owner process persists it.

    Initial/routine/repeated digests do not alert. Omitted packages and zero today
    never clear tracked history. No writer or notification dispatch lives here.
    """
    state = copy.deepcopy(previous_state) if previous_state is not None else {
        "profile": current["profile"], "latest_digest_time": None, "latest_revision": None, "packages": {}, "notified": []}
    if state.get("profile") != current["profile"]:
        raise ValueError("profile state differs")
    if not current.get("collection_success") or current.get("revision") is None:
        return {"state": "unavailable", "proposals": [], "next_state": state}
    latest = state.get("latest_digest_time")
    issued = _aware(current["source_digest_time"])
    if latest and issued <= _aware(latest):
        if issued == _aware(latest) and state.get("latest_revision") not in (None, current["revision"]):
            return {"state": "review_equal_revision", "proposals": [], "next_state": state}
        return {"state": "duplicate_or_out_of_order", "proposals": [], "next_state": state}
    if not current.get("complete"):
        return {"state": "partial_review", "proposals": [], "next_state": state}
    baseline = latest is None
    proposals = []
    for package in current["packages"]:
        ident = package["tracking_id"]
        old = state["packages"].get(ident)
        meaningful = (package["status"], package["eta_date"])
        # Unknown is a coverage gap, not a status change worth notifying.
        if (not baseline and old and package["status"] != "unknown"
                and meaningful != (old["status"], old["eta_date"])):
            token = _hash([current["profile"], ident, old["status"], old["eta_date"], *meaningful,
                           current["source_digest_time"]])
            if token not in state["notified"]:
                proposals.append({"type": "proposal", "action": "notify_meaningful_shipment_change", "token": token,
                                  "source_id": package["source_id"], "status": package["status"], "eta_date": package["eta_date"]})
                # Only a candidate token. Successful dispatch receipts must be
                # persisted by the existing coordinator writer, not this parser.
        state["packages"][ident] = {"status": package["status"], "eta_date": package["eta_date"]}
    state["latest_digest_time"] = current["source_digest_time"]
    state["latest_revision"] = current["revision"]
    return {"state": "baseline" if baseline else "changed" if proposals else "routine", "proposals": proposals, "next_state": state}


def planner_read_projection(digest: dict) -> dict:
    """Pure existing cached-adapter envelope; no read/render/save/scheduler."""
    rows = []
    if digest.get("collection_success"):
        for count in digest["counts"]:
            value = str(count["count"]) if count["count"] is not None else "conflicting/unknown"
            rows.append({"type": "fact", "source_id": f'usps:{digest["profile"]}:count:{count["scope"]}:{count["kind"]}',
                         "text": f'USPS digest reports {value} {count["kind"]}; scope={count["scope"]}; '
                                 f'date={count["date"] or "unqualified"}. This is not a global all-clear.'})
        for package in digest["packages"]:
            rows.append({"type": "fact", "source_id": package["source_id"],
                         "text": f'USPS tracking {package["tracking_id"]}: carrier status={package["status"]}; '
                                 f'ETA={package["eta_date"] or "unknown"}; owner receipt=unknown.'})
    return {"observation_kind": "source", "source_observed_at": digest.get("source_digest_time"),
            "source_timestamp_kind": "digest_issue_not_carrier_update", "collected_at": digest.get("source_observed_at"),
            "revision": digest.get("revision"), "complete": digest.get("complete", False),
            "collection_success": digest.get("collection_success", False), "rows": rows,
            "gaps": list(digest.get("gaps", []))}
