"""Append-only current revisions beside, never inside, immutable saved Briefs.

Only an already verified native/Core final may be committed. GET functions do
not create state, collect providers, alter history or initialize a journal.
"""

from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone

from api.core_brief_source import validate_brief_packet, valid_uuid
from api.core_source_contract import canonical_hash, canonical_json
from api.pa_daily_brief import canonical, SECTIONS


def _path(config, *, missing_ok=False):
    config.validate()
    root = config.directory
    if not root.exists() and missing_ok:
        return root / "current-refresh.json"
    if not root.is_dir() or root.stat().st_mode & 0o077:
        raise ValueError("brief_current_existing_private_directory_required")
    path = root / "current-refresh.json"
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("brief_current_symlink_rejected")
    return path


def _read(path, config):
    if not path.exists():
        return None
    if path.stat().st_mode & 0o077 or path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("brief_current_private_bounded_journal_required")
    with path.open("rb") as handle:
        store = json.load(handle)
    if (
        not isinstance(store, dict)
        or not {"schema", "profile", "routine_id", "revisions", "intents"} <= set(store)
        or not set(store) <= {"schema", "profile", "routine_id", "revisions", "intents", "interpretation_outcomes", "preadmission_outcomes", "start_failures"}
        or store["schema"] != "pa.brief.current-journal.v1"
        or store["profile"] != config.profile
        or store["routine_id"] != config.routine_id
        or not isinstance(store["revisions"], dict)
        or not isinstance(store["intents"], dict)
        or not isinstance(store.get("interpretation_outcomes", {}), dict)
        or not isinstance(store.get("preadmission_outcomes", {}), dict)
    ):
        raise ValueError("brief_current_journal_binding")
    return store


def _empty(config):
    return {
        "schema": "pa.brief.current-journal.v1",
        "profile": config.profile,
        "routine_id": config.routine_id,
        "revisions": {},
        "intents": {},
    }


def _save(path, store):
    raw = canonical(store).encode()
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError("brief_current_journal_limit")
    temp_fd, temp = tempfile.mkstemp(prefix=".current-refresh-", dir=path.parent)
    try:
        with os.fdopen(temp_fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _pending(config, rid, intent):
    if (
        not isinstance(intent, dict)
        or set(intent)
        != {
            "request_id",
            "session_id",
            "profile",
            "reserved_at",
            "local_date",
            "input_hash",
        }
        or intent["request_id"] != rid
        or intent["profile"] != config.profile
        or intent["input_hash"]
        != canonical_hash(
            {
                k: intent[k]
                for k in ["request_id", "session_id", "profile", "local_date"]
            }
        )
    ):
        raise ValueError("brief_current_intent_binding")
    return {
        "schema": "pa.brief.preview.v1",
        "profile": config.profile,
        "routine_id": config.routine_id,
        "request_id": rid,
        "session_id": intent["session_id"],
        "state": "collection_uncertain",
        "accepted": True,
        "execution": "unknown",
        "delivery": "not_started",
        "functional_verification": "unverified",
        "view_kind": "current_refresh",
        "local_date": intent["local_date"],
        "snapshot": None,
        "progress": "Current refresh is unresolved. Checking its existing receipt does not recollect or resend.",
    }


def reserve_current_refresh(config, request_id, session_id, *, prior_request_id=None):
    """One durable native invocation opportunity per exact scoped RID."""
    if not valid_uuid(request_id) or not isinstance(session_id, str) or not session_id:
        raise ValueError("brief_current_intent_identity")
    path = _path(config)
    lock_path = path.with_suffix(".lock")
    if lock_path.is_symlink():
        raise ValueError("brief_current_lock_symlink")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        store = _read(path, config) or _empty(config)
        prior = store["intents"].get(request_id)
        if prior is not None:
            if prior.get("session_id") != session_id:
                raise ValueError("brief_current_intent_scope_conflict")
            pending = _terminal_view(config, request_id, prior, store) or _pending(
                config, request_id, prior
            )
            return {
                "owned": False,
                "pending": pending,
                "intent": copy.deepcopy(prior),
            }
        for prior_id, outcome in store.get("interpretation_outcomes", {}).items():
            if outcome.get("proof", {}).get("session_id") == session_id:
                _terminal_view(config, prior_id, store["intents"][prior_id], store)
                raise ValueError(
                    "brief_current_terminal_scope_requires_distinct_session"
                )
        from api.pa_daily_brief import ZONE
        today = datetime.now(timezone.utc).astimezone(ZONE).date().isoformat()
        uncommitted = [rid for rid, intent in store["intents"].items()
                       if intent.get("local_date") == today and rid not in store["revisions"]]
        # A retained synchronous entry refusal is terminal, not unknown execution.
        # Reverify native absence; malformed or contradicted receipts fail closed.
        refused_starts = set()
        for rid in uncommitted:
            if rid in store.get('start_failures', {}):
                terminal = _terminal_view(config, rid, store['intents'][rid], store)
                if terminal.get('execution') == 'not_started':
                    refused_starts.add(rid)
        unresolved = [rid for rid in uncommitted if rid not in refused_starts]
        if unresolved and prior_request_id is None:
            old_id = max(unresolved, key=lambda key: store['intents'][key]['reserved_at'])
            # No invocation was reserved. Return exact old scope, never replay it.
            pending = _terminal_view(config, old_id, store['intents'][old_id], store) or _pending(config, old_id, store['intents'][old_id])
            return {'owned': False, 'intent': None, 'independent_required': pending}
        if any(store['intents'][rid]['session_id'] == session_id for rid in unresolved):
            raise ValueError('brief_independent_distinct_unresolved_scope_required')
        if prior_request_id is not None:
            if not valid_uuid(prior_request_id):
                raise ValueError("brief_independent_distinct_unresolved_scope_required")
            old = store["intents"].get(prior_request_id)
            if (prior_request_id == request_id
                    or prior_request_id not in set(unresolved) | refused_starts
                    or (old["session_id"] == session_id and prior_request_id not in refused_starts)):
                raise ValueError("brief_independent_distinct_unresolved_scope_required")
        elif unresolved:
            raise ValueError("brief_independent_explicit_request_required")
        from api.biggy_gpt_readiness import scope_readiness
        readiness = scope_readiness(config.profile+":"+session_id, request_id,
                                    state_dir=config.state_root/"biggy-gpt")
        if readiness["clean"] is not True:
            return {"owned": False, "refused": readiness, "intent": None}
        now = datetime.now(timezone.utc)

        intent = {
            "request_id": request_id,
            "session_id": session_id,
            "profile": config.profile,
            "local_date": now.astimezone(ZONE).date().isoformat(),
            "reserved_at": now.isoformat(),
        }
        intent["input_hash"] = canonical_hash(
            {
                k: intent[k]
                for k in ["request_id", "session_id", "profile", "local_date"]
            }
        )
        store["intents"][request_id] = intent
        _save(path, store)
        return {
            "owned": True,
            "pending": _pending(config, request_id, intent),
            "intent": copy.deepcopy(intent),
        }
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _verified_result(config, result, request_id):
    if not valid_uuid(request_id) or not isinstance(result, dict):
        raise ValueError("brief_current_request_identity")
    packet = result.get("source_packet")
    a = result.get("core_admission_receipt")
    d = result.get("core_source_disposition_receipt")
    e = result.get("core_source_result_receipt")
    r = result.get("core_disposition_receipt")
    if any(not isinstance(v, dict) for v in (packet, a, d, e, r)):
        raise ValueError("brief_current_verified_final_required")
    validate_brief_packet(packet, d.get("source_request"))
    scope = hashlib.sha256(
        (config.profile + ":" + packet["session_id"]).encode()
    ).hexdigest()
    common = {
        "request_id": request_id,
        "session_id": packet["session_id"],
        "conversation_scope_hash": scope,
    }
    if (
        packet["request_id"] != request_id
        or packet["refresh_id"] != request_id
        or packet["profile"] != config.profile
        or result.get("request_id") != request_id
        or result.get("session_id") != packet["session_id"]
        or any(any(v.get(k) != val for k, val in common.items()) for v in (a, d, e, r))
        or a.get("phase") != "admission"
        or a.get("status") != "accepted"
        or a.get("permitted") is not True
        or d.get("phase") != "disposition"
        or d.get("status") != "SOURCE_REQUESTED"
        or d.get("final_answer") is not False
        or e.get("phase") != "source_result"
        or e.get("status") != "EVIDENCE_READY"
        or e.get("final_answer") is not False
        or r.get("phase") != "final_disposition"
        or r.get("permitted") is not True
        or r.get("answer_scope") != "qualified_daily_brief_sources_only"
        or r.get("status")
        != ("COMPLETED" if packet["complete"] else "PARTIAL_EVIDENCE")
        or r.get("final_answer") is not packet["complete"]
        or result.get("final_answer") is not packet["complete"]
    ):
        raise ValueError("brief_current_final_scope_status")
    digest = canonical_hash(packet)
    if (
        e.get("source_packet") != packet
        or e.get("source_packet_canonical_json") != canonical_json(packet)
        or e.get("source_packet_hash") != digest
        or r.get("source_packet_hash") != digest
        or result.get("source_packet_hash") != digest
        or any(v.get("operation_id") != packet["operation_id"] for v in (a, d, e, r))
        or e.get("source_disposition_execution_id") != d.get("core_execution_id")
        or r.get("source_result_execution_id") != e.get("core_execution_id")
        or r.get("source_disposition_execution_id") != d.get("core_execution_id")
        or any(
            not isinstance(v.get("core_execution_id"), str)
            or not v["core_execution_id"]
            for v in (a, d, e, r)
        )
    ):
        raise ValueError("brief_current_final_source_binding")
    return copy.deepcopy(packet), copy.deepcopy(r)


def _snapshot(packet):
    sections = {
        name: {"sources": [], "gap": "no_qualified_source"} for name in SECTIONS
    }
    for row in packet["rows"]:
        sections[row["section"]]["sources"].append(
            {
                "source": row["name"],
                "state": row["state"],
                "revision": row["revision"],
                "observed_at": row["observed_at"],
                "fetched_at": row["fetched_at"],
                "coverage": json.loads(row["coverage_json"]),
                "rows": json.loads(row["rows_json"]),
                "evidence_hash": row["evidence_hash"],
                "gap": row["gap"],
            }
        )
        sections[row["section"]]["gap"] = None
    sections["coverage"] = {
        "sources": [
            {"source": r["name"], "state": r["state"], "gap": r["gap"]}
            for r in packet["rows"]
        ],
        "gap": None,
    }
    presentation = canonical(
        {
            "local_date": packet["local_date"],
            "timezone": packet["timezone"],
            "sections": sections,
            "view_kind": "current_refresh",
            "refresh_id": packet["refresh_id"],
            "source_complete": packet["complete"],
            "source_gaps": packet["gaps"],
        }
    )
    return {
        "run_id": "daily-brief:" + packet["local_date"],
        "local_date": packet["local_date"],
        "started_at": packet["source_observed_at"],
        "evidence_cutoff": packet["source_observed_at"],
        "collection_deadline": packet["source_observed_at"],
        "presentation_revision": hashlib.sha256(presentation.encode()).hexdigest(),
        "sources": copy.deepcopy(packet["rows"]),
        "presentation_json": presentation,
        "view_kind": "current_refresh",
        "refresh_id": packet["refresh_id"],
        "source_revision": packet["source_revision"],
    }


def _response(config, row, request_id):
    body = row["body"]
    if (
        not isinstance(body, str)
        or hashlib.sha256(body.encode()).hexdigest() != row["digest"]
    ):
        raise ValueError("brief_current_revision_integrity")
    data = json.loads(body)
    if (
        data["request_id"] != request_id
        or data["profile"] != config.profile
        or data["routine_id"] != config.routine_id
    ):
        raise ValueError("brief_current_read_binding")
    snapshot = data["snapshot"]
    if (
        hashlib.sha256(snapshot["presentation_json"].encode()).hexdigest()
        != snapshot["presentation_revision"]
    ):
        raise ValueError("brief_current_presentation_integrity")
    return data


def lookup_current_refresh(config, request_id):
    if not valid_uuid(request_id):
        raise ValueError("brief_current_request_identity")
    store = _read(_path(config, missing_ok=True), config)
    row = store["revisions"].get(request_id) if store else None
    if row is not None:
        return _response(config, row, request_id)
    intent = store["intents"].get(request_id) if store else None
    return (
        (
            _terminal_view(config, request_id, intent, store)
            or _pending(config, request_id, intent)
        )
        if intent is not None
        else None
    )


def project_retained_current_refresh(config, request_id, result):
    """Pure exact-final read-through, explicitly NOT a committed Brief revision.

    The caller supplies the authoritative retained native/Core reconstruction.
    No lock/create/save/ACK/source/native operation occurs on this path.
    """
    if not valid_uuid(request_id):
        raise ValueError("brief_current_request_identity")
    store = _read(_path(config, missing_ok=True), config)
    if store is None or request_id not in store["intents"]:
        raise ValueError("brief_current_final_intent_missing")
    if request_id in store["revisions"]:
        return _response(config, store["revisions"][request_id], request_id)
    intent = store["intents"][request_id]
    terminal = _terminal_view(config, request_id, intent, store)
    if terminal is not None:
        return terminal
    pending = _pending(config, request_id, intent)
    packet, final = _verified_result(config, result, request_id)
    if (packet["session_id"] != intent["session_id"]
            or packet["local_date"] != intent["local_date"]):
        raise ValueError("brief_current_final_intent_scope_date")
    return {
        **pending,
        "execution": "retained_final_not_committed",
        "current_revision_committed": False,
        "retained_final_available": True,
        "final_answer": False,
        "progress": "Verified Core result recovered; the current Brief has not been committed. Nothing was resent.",
        "retained_final_preview": {
            "request_id": request_id,
            "session_id": intent["session_id"],
            "profile": config.profile,
            "local_date": packet["local_date"],
            "source_complete": packet["complete"],
            "source_gaps": copy.deepcopy(packet["gaps"]),
            "core_status": final["status"],
            "core_final_answer": final["final_answer"],
            "core_execution_id": final["core_execution_id"],
            "source_packet_hash": canonical_hash(packet),
            "core_receipt": {key: copy.deepcopy(final[key]) for key in (
                "phase", "request_id", "session_id", "profile", "namespace",
                "answer_scope", "permitted", "status", "final_answer",
                "source_packet_hash", "core_execution_id")},
            "snapshot": _snapshot(packet),
        },
    }


def current_refresh_request(config, *, committed_only=False):
    store = _read(_path(config, missing_ok=True), config)
    if not store or not store["intents"]:
        return None
    from api.pa_daily_brief import ZONE

    today = datetime.now(timezone.utc).astimezone(ZONE).date().isoformat()
    eligible = [
        rid
        for rid, intent in store["intents"].items()
        if intent.get("local_date") == today
    ]
    if committed_only:
        eligible = [key for key in eligible if key in store["revisions"]]
    if not eligible:
        return None
    rid = max(eligible, key=lambda key: store["intents"][key]["reserved_at"])
    if rid in store["revisions"]:
        _response(config, store["revisions"][rid], rid)
    else:
        _terminal_view(config, rid, store["intents"][rid], store) or _pending(
            config, rid, store["intents"][rid]
        )
    return rid


def commit_current_refresh(config, result, request_id):
    packet, final = _verified_result(config, result, request_id)
    path = _path(config)
    lock_path = path.with_suffix(".lock")
    if lock_path.is_symlink():
        raise ValueError("brief_current_lock_symlink")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        store = _read(path, config) or _empty(config)
        if request_id in store.get("interpretation_outcomes", {}) or request_id in store.get("preadmission_outcomes", {}):
            raise ValueError("brief_current_terminal_request_cannot_commit")
        intent = store["intents"].get(request_id)
        if (
            intent is None
            or intent.get("session_id") != packet["session_id"]
            or intent.get("local_date") != packet["local_date"]
        ):
            raise ValueError("brief_current_final_intent_missing")
        _pending(config, request_id, intent)
        prior = store["revisions"].get(request_id)
        digest = canonical_hash(packet)
        if prior is not None:
            if (
                prior["source_packet_hash"] != digest
                or prior["core_execution_id"] != final["core_execution_id"]
            ):
                raise ValueError("brief_current_immutable_revision_conflict")
            return _response(config, prior, request_id)
        data = {
            "schema": "pa.brief.preview.v1",
            "profile": config.profile,
            "routine_id": config.routine_id,
            "request_id": request_id,
            "state": "ready",
            "accepted": True,
            "execution": "complete",
            "delivery": "not_started",
            "functional_verification": "unverified",
            "local_date": packet["local_date"],
            "view_kind": "current_refresh",
            "source_complete": packet["complete"],
            "source_gaps": packet["gaps"],
            "core_status": final["status"],
            "core_execution_id": final["core_execution_id"],
            "snapshot": _snapshot(packet),
        }
        body = canonical(data)
        store["revisions"][request_id] = {
            "body": body,
            "digest": hashlib.sha256(body.encode()).hexdigest(),
            "source_packet_hash": digest,
            "core_execution_id": final["core_execution_id"],
            "committed_at": datetime.now(timezone.utc).isoformat(),
        }
        _save(path, store)
        return _response(config, store["revisions"][request_id], request_id)
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


_TERMINAL_PROOF_KEYS = {
    "schema",
    "source",
    "request_id",
    "session_id",
    "profile",
    "scope_hash",
    "parent_input_hash",
    "child_request_id",
    "child_input_hash",
    "native_thread_id",
    "native_turn_id",
    "terminal_status",
    "completed_at",
    "observed_at",
    "source_result_execution_id",
    "source_packet_hash",
    "evidence_sha256",
}


def _terminal_binding(config, request_id, proof, native):
    """Match supported terminal evidence to retained metadata, never elapsed time."""
    from api.core_disposition_journal import source_interpretation_request_id
    from api.core_brief_source import source_clock

    if (
        not isinstance(proof, dict)
        or set(proof) != _TERMINAL_PROOF_KEYS
        or proof["schema"] != "pa.brief.interpretation-terminal.v1"
        or proof["source"] != "supported_codex_read_thread"
        or proof["request_id"] != request_id
        or not valid_uuid(request_id)
        or proof["profile"] != config.profile
        or config.profile != "biggy"
        or proof["terminal_status"] not in {"interrupted", "failed"}
        or not isinstance(proof["session_id"], str)
        or not proof["session_id"]
    ):
        raise ValueError("brief_terminal_supported_proof_required")
    for key in (
        "scope_hash",
        "parent_input_hash",
        "child_input_hash",
        "source_packet_hash",
        "evidence_sha256",
    ):
        if (
            not isinstance(proof[key], str)
            or len(proof[key]) != 64
            or any(c not in "0123456789abcdef" for c in proof[key])
        ):
            raise ValueError("brief_terminal_hash_invalid")
    scope = hashlib.sha256(
        (config.profile + ":" + proof["session_id"]).encode()
    ).hexdigest()
    parent = native.get("requests", {}).get(request_id)
    if (
        scope != proof["scope_hash"]
        or not isinstance(parent, dict)
        or parent.get("scope_hash") != scope
        or parent.get("input_hash") != proof["parent_input_hash"]
    ):
        raise ValueError("brief_terminal_parent_scope_mismatch")
    phase = parent.get("core_phases", {}).get("source_result", {})
    evidence = phase.get("receipt", {})
    source = parent.get("brief_source_read", {})
    request = source.get("request")
    packet = source.get("packet")
    if (
        source.get("state") != "completed"
        or phase.get("state") != "evidence_ready"
        or evidence.get("status") != "EVIDENCE_READY"
        or evidence.get("phase") != "source_result"
        or evidence.get("namespace") != "daily_brief"
        or evidence.get("profile") != config.profile
        or evidence.get("input_hash") != proof["parent_input_hash"]
        or evidence.get("final_answer") is not False
        or evidence.get("permitted") is not True
        or evidence.get("request_id") != request_id
        or evidence.get("session_id") != proof["session_id"]
        or evidence.get("conversation_scope_hash") != scope
        or evidence.get("core_execution_id") != proof["source_result_execution_id"]
        or evidence.get("source_packet_hash") != proof["source_packet_hash"]
        or evidence.get("source_packet") != packet
    ):
        raise ValueError("brief_terminal_source_receipt_mismatch")
    validate_brief_packet(packet, request)
    if canonical_hash(packet) != proof["source_packet_hash"]:
        raise ValueError("brief_terminal_source_packet_mismatch")
    original_grant = parent.get("core_admission", {})
    disposition = parent.get("core_disposition", {}).get("receipt", {})
    operation = original_grant.get("operation_id")
    if (
        original_grant.get("request_id") != request_id
        or original_grant.get("scope_hash") != scope
        or original_grant.get("input_hash") != proof["parent_input_hash"]
        or original_grant.get("status") != "accepted"
        or original_grant.get("native_rpc_allowed") is not True
        or evidence.get("operation_id") != operation
        or evidence.get("admission_execution_id")
        != original_grant.get("core_execution_id")
        or disposition.get("status") != "SOURCE_REQUESTED"
        or disposition.get("request_id") != request_id
        or evidence.get("source_disposition_execution_id")
        != disposition.get("core_execution_id")
    ):
        raise ValueError("brief_terminal_original_core_chain_mismatch")
    child_id = source_interpretation_request_id(
        scope, request_id, operation, proof["source_packet_hash"]
    )
    child = native.get("requests", {}).get(child_id)
    if (
        proof["child_request_id"] != child_id
        or child_id == request_id
        or not isinstance(child, dict)
        or child.get("scope_hash") != scope
        or child.get("input_hash") != proof["child_input_hash"]
        or child.get("native_thread_id") != proof["native_thread_id"]
        or child.get("native_turn_id") != proof["native_turn_id"]
        or child.get("state") not in {"accepted", "interrupted", "failed"}
        or child.get("state") != "accepted"
        and child.get("state") != proof["terminal_status"]
    ):
        raise ValueError("brief_terminal_child_identity_mismatch")
    grant = child.get("core_admission", {})
    if (
        grant.get("request_id") != child_id
        or grant.get("scope_hash") != scope
        or grant.get("input_hash") != proof["child_input_hash"]
        or grant.get("status") != "accepted"
        or grant.get("native_rpc_allowed") is not True
    ):
        raise ValueError("brief_terminal_child_admission_missing")
    final = parent.get("core_phases", {}).get("final_disposition")
    if final is not None:
        raise ValueError("brief_terminal_final_phase_exists")
    completed, observed = (
        source_clock(proof["completed_at"]),
        source_clock(proof["observed_at"]),
    )
    if observed < completed or completed < source_clock(source["finished_at"]):
        raise ValueError("brief_terminal_evidence_clock_invalid")
    return packet


def _read_terminal_native(config):
    root = config.state_root / "biggy-gpt"
    path = root / "conversation.json"
    if (
        any(p.is_symlink() for p in (path, *path.parents))
        or not path.is_file()
        or path.stat().st_size > 64 * 1024 * 1024
    ):
        raise ValueError("brief_terminal_native_journal_unqualified")
    with path.open("rb") as handle:
        return json.load(handle)


def _terminal_view(config, request_id, intent, store):
    failure = store.get('start_failures', {}).get(request_id)
    if failure is not None:
        from api.biggy_gpt_readiness import scope_readiness
        check = scope_readiness(config.profile+':'+intent['session_id'], request_id, state_dir=config.state_root/'biggy-gpt')
        if (failure.get('session_id') != intent['session_id'] or failure.get('request_id') != request_id
                or failure.get('failure_hash') != canonical_hash(failure.get('proof'))
                or check.get('request_absent') is not True):
            raise ValueError('brief_start_failure_contradicted')
        result = _pending(config, request_id, intent)
        result.update(state='collection_failed', execution='not_started', final_answer=False,
            pre_admission_refusal='native_entry_failed', intent_reserved=True, replay_allowed=False,
            error_code=failure['proof']['error_code'], error_type=failure['proof']['error_type'],
            new_request_allowed=check.get('clean') is True,
            progress='This collection did not start. A new explicit request may use an idle, clean conversation; this receipt will not be replayed.')
        return result
    entry = store.get("interpretation_outcomes", {}).get(request_id)
    if entry is None:
        return _preadmission_view(config, request_id, intent, store)
    if (
        not isinstance(entry, dict)
        or set(entry)
        != {"proof", "proof_hash", "prior_receipt", "prior_receipt_hash", "recorded_at"}
        or entry["proof_hash"] != canonical_hash(entry["proof"])
        or entry["prior_receipt_hash"] != canonical_hash(entry["prior_receipt"])
        or entry["prior_receipt"] != _pending(config, request_id, intent)
    ):
        raise ValueError("brief_terminal_attestation_integrity")
    proof = entry["proof"]
    if proof.get("session_id") != intent["session_id"]:
        raise ValueError("brief_terminal_intent_scope_mismatch")
    _terminal_binding(config, request_id, proof, _read_terminal_native(config))
    result = copy.deepcopy(entry["prior_receipt"])
    result.update(
        state="collection_failed",
        execution="interpretation_terminal",
        final_answer=False,
        terminal_attested=True,
        next_refresh_allowed=True,
        next_refresh_requires_distinct_session=True,
        replay_allowed=False,
        terminal_evidence=copy.deepcopy(proof),
        progress="Sources were collected, but their interpretation ended before a current Brief was saved. Nothing was resent. A new refresh requires a new explicit action.",
    )
    return result


def attest_interpretation_terminal(config, request_id, proof, *, verify_terminal):
    """Trusted local reconciliation only; no endpoint, RPC, source read or native write.

    verify_terminal is supplied by the coordinator that actually read supported
    exact-thread terminal evidence. Neither a UI body nor a model can supply it.
    The prior unknown receipt stays retained verbatim with its hash.
    """
    if (
        not callable(verify_terminal)
        or verify_terminal(copy.deepcopy(proof)) is not True
    ):
        raise ValueError("brief_terminal_actual_supported_verification_required")
    path = _path(config)
    lock_path = path.with_suffix(".lock")
    native_lock_path = config.state_root / "biggy-gpt/conversation.lock"
    if lock_path.is_symlink() or native_lock_path.is_symlink():
        raise ValueError("brief_terminal_lock_symlink")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with native_lock_path.open("r+") as native_lock:
            fcntl.flock(native_lock, fcntl.LOCK_EX)
            store = _read(path, config)
            if (
                store is None
                or request_id not in store["intents"]
                or request_id in store["revisions"]
            ):
                raise ValueError("brief_terminal_uncommitted_intent_required")
            intent = store["intents"][request_id]
            if intent["session_id"] != proof.get("session_id"):
                raise ValueError("brief_terminal_intent_scope_mismatch")
            _terminal_binding(config, request_id, proof, _read_terminal_native(config))
            prior = _pending(config, request_id, intent)
            entry = {
                "proof": copy.deepcopy(proof),
                "proof_hash": canonical_hash(proof),
                "prior_receipt": prior,
                "prior_receipt_hash": canonical_hash(prior),
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            }
            outcomes = store.setdefault("interpretation_outcomes", {})
            existing = outcomes.get(request_id)
            if existing is not None:
                if existing["proof_hash"] != entry["proof_hash"]:
                    raise ValueError("brief_terminal_attestation_conflict")
            else:
                outcomes[request_id] = entry
                _save(path, store)
            return _terminal_view(config, request_id, intent, store)
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def preadmission_refusal(config, request_id, session_id, reason, *, intent_reserved=False):
    if reason not in {'history_reconciliation_required','scope_unresolved','journal_unavailable','request_already_reserved'}:
        raise ValueError('brief_preadmission_reason_invalid')
    return {'schema':'pa.brief.preview.v1', 'profile':config.profile, 'routine_id':config.routine_id,
            'request_id':request_id, 'session_id':session_id, 'view_kind':'current_refresh',
            'state':'collection_failed', 'execution':'not_started', 'delivery':'not_started',
            'snapshot':None, 'final_answer':False, 'replay_allowed':False,
            'pre_admission_refusal':reason, 'intent_reserved':intent_reserved}


def _preadmission_view(config, request_id, intent, store):
    entry = store.get('preadmission_outcomes', {}).get(request_id)
    if entry is None:
        return None
    expected = {'request_id':request_id, 'session_id':intent['session_id'], 'profile':config.profile,
                'reason':'history_reconciliation_required'}
    if (not isinstance(entry,dict) or set(entry) != {'proof','proof_hash','recorded_at'}
            or entry['proof'] != expected or entry['proof_hash'] != canonical_hash(expected)):
        raise ValueError('brief_preadmission_outcome_binding')
    from api.biggy_gpt_readiness import scope_readiness
    proof = scope_readiness(config.profile+':'+intent['session_id'], request_id,
                            state_dir=config.state_root/'biggy-gpt')
    if proof['request_absent'] is not True:
        raise ValueError('brief_preadmission_outcome_contradicted')
    return preadmission_refusal(config, request_id, intent['session_id'], expected['reason'], intent_reserved=True)


def record_preadmission_refusal(config, request_id, session_id, result):
    """Only the just-returned native refusal; never infer a historical outcome."""
    if (not isinstance(result,dict) or result.get('backend') != 'gpt'
            or result.get('delivery_state') != 'history_reconciliation_required'
            or result.get('timing',{}).get('request_id') != request_id):
        raise ValueError('brief_actual_preadmission_refusal_required')
    from api.biggy_gpt_readiness import scope_readiness
    proof = scope_readiness(config.profile+':'+session_id, request_id,
                            state_dir=config.state_root/'biggy-gpt')
    if proof['request_absent'] is not True or proof['reason'] != 'history_reconciliation_required':
        raise ValueError('brief_preadmission_absence_unqualified')
    path = _path(config); lock = path.with_suffix('.lock')
    if lock.is_symlink(): raise ValueError('brief_current_lock_symlink')
    fd = os.open(lock, os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        store = _read(path, config)
        intent = store['intents'].get(request_id) if store else None
        if not intent or intent['session_id'] != session_id or request_id in store['revisions']:
            raise ValueError('brief_preadmission_intent_required')
        outcome = {'request_id':request_id, 'session_id':session_id, 'profile':config.profile,
                   'reason':'history_reconciliation_required'}
        store.setdefault('preadmission_outcomes',{}).setdefault(request_id,
            {'proof':outcome, 'proof_hash':canonical_hash(outcome), 'recorded_at':datetime.now(timezone.utc).isoformat()})
        _save(path, store)
        return _preadmission_view(config, request_id, intent, store)
    finally:
        fcntl.flock(fd,fcntl.LOCK_UN); os.close(fd)


def record_start_failure(config, request_id, session_id, error):
    """Synchronous failed entry plus SELECT-only native absence; never replay this RID."""
    from api.biggy_gpt_readiness import scope_readiness
    check = scope_readiness(config.profile+':'+session_id, request_id, state_dir=config.state_root/'biggy-gpt')
    if check.get('request_absent') is not True or check.get('clean') is not True:
        raise ValueError('brief_start_failure_native_outcome_uncertain')
    # Avoid provider text, paths, payloads, or credentials in persistent/UI diagnostics.
    value = str(error)
    code = value if re.fullmatch(r'[a-z][a-z0-9_]{2,120}', value) else 'native_entry_binding_rejected'
    proof = {'error_code':code, 'error_type':type(error).__name__}
    path = _path(config); lock_path = path.with_suffix('.lock')
    fd = os.open(lock_path, os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        store = _read(path, config)
        intent = store.get('intents',{}).get(request_id) if store else None
        if not intent or intent['session_id'] != session_id or request_id in store['revisions']:
            raise ValueError('brief_start_failure_intent_unqualified')
        store.setdefault('start_failures',{}).setdefault(request_id, {
            'request_id':request_id, 'session_id':session_id, 'proof':proof,
            'failure_hash':canonical_hash(proof), 'recorded_at':datetime.now(timezone.utc).isoformat()})
        _save(path,store)
        return _terminal_view(config,request_id,intent,store)
    finally:
        fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
