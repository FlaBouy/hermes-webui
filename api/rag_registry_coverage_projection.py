"""R8 registry coverage projection for argus_world._ingest_overview (viewer postimage r8.1)."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

JOB_ACTIVE_UNCERTAIN = frozenset({"QUEUED", "RUNNING", "UNCERTAIN"})
JOB_FAIL_TERMINAL = frozenset({"FAILED", "BLOCKED", "NEEDS_REVIEW"})

ZERO_CHUNKS_SOURCE = "Projects/Projects - 2026/ARGUS Production Acceptance/zero-chunks.pdf"
ZERO_CHUNKS_KNOWN_SHA = "1916d73f48aebcdec0dbcac9005822fc670a20a20e8f5ba405d9e08e48ad282c"

COHORT_TEST_ONLY_SOURCE = "Projects/Projects - 2026/26HOS-006/12-1-0104.pdf"

REGISTRY_SNAPSHOT_TTL_SECONDS = 90.0

OWNER_PRESERVE_STATES = frozenset({"parked", "deferred"})


@dataclass(frozen=True)
class RegistryPaths:
    review_root: Path
    generations_db: Path
    jobs_db: Path
    control_path: Path
    backlog_cohort_path: Path


def resolve_registry_paths() -> RegistryPaths:
    review_root = Path(
        os.environ.get("ARGUS_REVIEW_STATE_DIR")
        or Path.home() / ".jarvis_rag_status/project-review/registry"
    ).expanduser()
    project_review = review_root.parent if review_root.name == "registry" else review_root
    return RegistryPaths(
        review_root=review_root,
        generations_db=review_root / "generations.sqlite3",
        jobs_db=review_root / "problem-actions.sqlite3",
        control_path=project_review / "control.json",
        backlog_cohort_path=review_root / "backlog-cohort.json",
    )


def _sqlite_file_identity(db_path: Path) -> str:
    """Identity includes main file and -wal/-shm when present (WAL commits may not change main size/mtime)."""
    try:
        st = db_path.stat()
        parts = [f"main:{st.st_mtime_ns}:{st.st_size}"]
    except OSError:
        return f"missing:{db_path}"
    for suffix in ("-wal", "-shm"):
        side = Path(str(db_path) + suffix)
        if side.is_file():
            try:
                sst = side.stat()
                parts.append(f"{suffix[1:]}:{sst.st_mtime_ns}:{sst.st_size}")
            except OSError:
                parts.append(f"{suffix[1:]}:stat_error")
    return "|".join(parts)


def _library_root_identity(lib_root: Path | None) -> str:
    if lib_root is None:
        return "none"
    try:
        return str(lib_root.expanduser().resolve())
    except (OSError, RuntimeError, ValueError):
        return f"unresolved:{lib_root}"


class _RegistrySnapshotCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key: tuple[str, str, str] | None = None
        self._built_at = 0.0
        self._terminal_rows: list[dict[str, Any]] = []
        self._jobs_by_source: dict[str, dict[str, Any]] = {}
        self._path_snapshot: dict[str, dict[str, Any]] = {}
        self._parse_errors = 0
        self._db_available = False
        self._jobs_query_error = False
        self._collection_key_filtered = 0

    def _cache_key(
        self,
        generations_db: Path,
        jobs_db: Path | None,
        lib_root: Path | None,
    ) -> tuple[str, str, str]:
        g_id = _sqlite_file_identity(generations_db) if generations_db.is_file() else str(generations_db)
        j_id = "none"
        if jobs_db and jobs_db.is_file():
            j_id = _sqlite_file_identity(jobs_db)
        return (g_id, j_id, _library_root_identity(lib_root))

    def get(
        self,
        *,
        generations_db: Path,
        jobs_db: Path | None,
        lib_root: Path | None,
        sources_needed: set[str],
        now: float,
    ) -> tuple[
        list[dict[str, Any]],
        dict[str, dict[str, Any]],
        dict[str, dict[str, Any]],
        str,
        bool,
        int,
        bool,
        int,
    ]:
        key = self._cache_key(generations_db, jobs_db, lib_root)
        with self._lock:
            stale = (now - self._built_at) > REGISTRY_SNAPSHOT_TTL_SECONDS
            if self._key != key or stale:
                (
                    self._terminal_rows,
                    self._jobs_by_source,
                    self._parse_errors,
                    self._db_available,
                    self._jobs_query_error,
                    self._collection_key_filtered,
                ) = _load_batch_sqlite(generations_db, jobs_db)
                self._path_snapshot = _batch_path_snapshot(
                    lib_root, [r["source"] for r in self._terminal_rows if r.get("source")]
                )
                self._key = key
                self._built_at = now
                freshness = "fresh"
            else:
                freshness = "cached"
            missing = sources_needed - set(self._path_snapshot)
            if missing:
                self._path_snapshot.update(_batch_path_snapshot(lib_root, sorted(missing)))
            return (
                self._terminal_rows,
                self._jobs_by_source,
                dict(self._path_snapshot),
                freshness,
                self._db_available,
                self._parse_errors,
                self._jobs_query_error,
                self._collection_key_filtered,
            )


_SNAPSHOT = _RegistrySnapshotCache()


def parse_jarvis_kb_key(key: str) -> tuple[str | None, str | None, str | None]:
    try:
        parsed = json.loads(key)
    except (json.JSONDecodeError, TypeError):
        return None, None, "malformed_key_json"
    if not isinstance(parsed, list) or len(parsed) != 2:
        return None, None, "malformed_key_shape"
    collection, source = parsed[0], parsed[1]
    if collection != "jarvis_kb":
        return None, None, "wrong_collection"
    if not isinstance(source, str) or not source.strip():
        return None, None, "missing_source"
    return collection, source, None


def validate_library_relative_source(source: str) -> tuple[bool, str | None]:
    if PurePosixPath(source).is_absolute():
        return False, "absolute_path"
    if ".." in PurePosixPath(source).parts:
        return False, "parent_traversal"
    if source.startswith("/") or "\\" in source:
        return False, "non_posix_relative"
    return True, None


def safe_library_path(lib_root: Path | None, source: str) -> tuple[Path | None, str | None]:
    ok, reason = validate_library_relative_source(source)
    if not ok:
        return None, reason
    if lib_root is None:
        return None, "lib_root_unavailable"
    try:
        root = lib_root.resolve()
        path = (lib_root / source).resolve()
        path.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None, "symlink_escape_outside_library"
    return path, None


def void_folder_obsolete(source: str) -> bool:
    parts = [p.casefold() for p in PurePosixPath(source).parts[:-1]]
    return "void" in parts


def hash_binding_from_cached_ingest(
    manifest_hash: str | None,
    *,
    library_realpath: str | None,
    ingest_path_digests: dict[str, str] | None,
) -> str:
    """Cached ingest index only — not a foreground byte read and not watcher freshness certification."""
    if not manifest_hash:
        return "unknown_no_manifest_hash"
    if not ingest_path_digests or not library_realpath:
        return "unknown_not_in_cached_ingest_index"
    cached = ingest_path_digests.get(library_realpath)
    if cached is None:
        return "unknown_not_in_cached_ingest_index"
    if cached == manifest_hash:
        return "bound_match_cached_ingest_index"
    return "bound_mismatch_cached_ingest_index"


def load_review_control_excluded(control_path: Path) -> tuple[set[str], dict[str, Any]]:
    try:
        raw = control_path.read_text(encoding="utf-8")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("control_payload_not_object")
        excluded = payload.get("excluded_sources") or []
        if not isinstance(excluded, list):
            raise ValueError("excluded_sources_not_list")
        return set(str(s) for s in excluded if s), {
            "control_available": True,
            "control_path": str(control_path),
            "control_excluded_count": len(excluded),
        }
    except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
        return set(), {
            "control_available": False,
            "control_path": str(control_path),
            "control_unavailable_reason": str(exc.__class__.__name__),
        }


def load_backlog_cohort_policy(cohort_path: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    try:
        raw = cohort_path.read_text(encoding="utf-8")
        spec = json.loads(raw)
        if not isinstance(spec, dict):
            raise ValueError("cohort_payload_not_object")
        if spec.get("schema") != "argus.review.backlog.v1":
            raise ValueError("schema_mismatch")
        if spec.get("collection") != "jarvis_kb":
            raise ValueError("collection_mismatch")
        rows = spec.get("sources") or []
        if not isinstance(rows, list):
            raise ValueError("sources_not_list")
        policy: dict[str, dict[str, Any]] = {}
        for row in rows:
            if isinstance(row, dict) and row.get("source"):
                policy[str(row["source"])] = row
        return policy, {
            "cohort_policy_available": True,
            "cohort_policy_path": str(cohort_path),
            "cohort_policy_source_count": len(policy),
        }
    except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
        return {}, {
            "cohort_policy_available": False,
            "cohort_policy_path": str(cohort_path),
            "cohort_policy_unavailable_reason": str(exc.__class__.__name__),
        }


def cohort_gap_suppressed(source: str, cohort_policy: dict[str, dict[str, Any]]) -> bool:
    row = cohort_policy.get(source)
    if not row:
        return False
    disposition = row.get("disposition")
    return disposition in {"test_only_excluded", "obsolete_excluded"}


def _load_batch_sqlite(
    generations_db: Path,
    jobs_db: Path | None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], int, bool, bool, int]:
    rows: list[dict[str, Any]] = []
    parse_errors = 0
    collection_key_filtered = 0
    jobs_query_error = False
    if not generations_db.is_file():
        return rows, {}, 0, False, False, 0
    try:
        conn = sqlite3.connect(f"file:{generations_db.resolve()}?mode=ro", uri=True)
    except (OSError, sqlite3.Error):
        return rows, {}, 1, False, False, 0
    conn.execute("PRAGMA query_only=ON")
    try:
        try:
            cur = conn.execute("SELECT key, active, lease, record FROM documents")
        except sqlite3.Error:
            parse_errors += 1
            return rows, {}, parse_errors, True, False, collection_key_filtered
        for key, active, lease, rec in cur:
            _coll, source, err = parse_jarvis_kb_key(key)
            if err == "wrong_collection":
                collection_key_filtered += 1
                continue
            if err or not source:
                parse_errors += 1
                continue
            ok, _v_err = validate_library_relative_source(source)
            if not ok:
                parse_errors += 1
                continue
            try:
                r = json.loads(rec)
            except (json.JSONDecodeError, TypeError):
                parse_errors += 1
                continue
            if not isinstance(r, dict):
                parse_errors += 1
                continue
            state = r.get("state")
            if state not in ("FAILED", "NEEDS_REVIEW"):
                continue
            manifest = r.get("manifest") if isinstance(r.get("manifest"), dict) else {}
            rows.append(
                {
                    "source": source,
                    "registry_state": state,
                    "manifest_source_hash": manifest.get("source_hash"),
                    "active_generation": r.get("active_generation") or active,
                    "lease": lease,
                    "registry_error": (str(r.get("error") or ""))[:512],
                }
            )
    finally:
        conn.close()

    jobs: dict[str, dict[str, Any]] = {}
    if jobs_db and jobs_db.is_file():
        try:
            jconn = sqlite3.connect(f"file:{jobs_db.resolve()}?mode=ro", uri=True)
            jconn.execute("PRAGMA query_only=ON")
            try:
                for source, state, result in jconn.execute(
                    "SELECT source, state, result FROM jobs ORDER BY queued DESC"
                ):
                    if source in jobs:
                        continue
                    jobs[source] = {
                        "observed": True,
                        "job_state": state,
                        "result_excerpt": (result or "")[:200] if result else None,
                    }
            except sqlite3.Error:
                jobs_query_error = True
            jconn.close()
        except sqlite3.Error:
            jobs_query_error = True
    return rows, jobs, parse_errors, True, jobs_query_error, collection_key_filtered


def _batch_path_snapshot(lib_root: Path | None, sources: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for source in sources:
        if not source:
            continue
        path, err = safe_library_path(lib_root, source)
        if err:
            out[source] = {
                "presence": "unknown_path_invalid" if err != "lib_root_unavailable" else "unknown",
                "library_realpath": None,
            }
            continue
        assert path is not None
        try:
            realpath = os.path.realpath(str(path))
        except OSError:
            realpath = None
        try:
            if path.is_file():
                presence = "present"
            elif path.exists():
                presence = "present_non_file"
            else:
                presence = "absent"
        except OSError:
            presence = "unknown_stat_error"
        out[source] = {"presence": presence, "library_realpath": realpath}
    return out


def latest_job_assessment(job: dict[str, Any] | None) -> dict[str, Any]:
    if not job or not job.get("observed"):
        return {"observed": False, "fail_closed": False}
    state = str(job.get("job_state") or "")
    fail_closed = state in JOB_ACTIVE_UNCERTAIN or state in JOB_FAIL_TERMINAL
    return {
        "observed": True,
        "job_state": state,
        "fail_closed": fail_closed,
        "result_excerpt": job.get("result_excerpt"),
    }


def _row_owner_preserved(existing: dict[str, Any]) -> bool:
    if existing.get("state") in OWNER_PRESERVE_STATES:
        return True
    if existing.get("radar_disposition") == "deferred":
        return True
    if existing.get("project_review_outcome") == "parked_owner_decision":
        return True
    return False


def build_gap_row(
    row: dict[str, Any],
    *,
    path_info: dict[str, Any],
    control_excluded: set[str],
    cohort_policy: dict[str, dict[str, Any]],
    ingest_path_digests: dict[str, str] | None,
) -> tuple[dict[str, Any] | None, str | None]:
    source = row["source"]
    if source in control_excluded:
        return None, "control_excluded"
    if void_folder_obsolete(source):
        return None, "void_folder"
    if cohort_gap_suppressed(source, cohort_policy):
        return None, "cohort_policy"
    presence = path_info.get("presence") or "unknown"
    if presence == "absent":
        return None, "library_absent"

    binding = hash_binding_from_cached_ingest(
        row.get("manifest_source_hash"),
        library_realpath=path_info.get("library_realpath"),
        ingest_path_digests=ingest_path_digests,
    )
    projection_state = "issue"
    if presence in {"unknown", "unknown_stat_error", "unknown_path_invalid", "present_non_file"}:
        projection_state = "unknown"
    if binding.startswith("unknown"):
        projection_state = "unknown" if projection_state == "unknown" else "issue"

    classification = "registry_coverage_gap"
    if source == ZERO_CHUNKS_SOURCE:
        classification = "empty_source_candidate_retained_failure"

    return {
        "source": source,
        "registry_state": row["registry_state"],
        "library_presence": presence,
        "manifest_source_hash": row.get("manifest_source_hash"),
        "hash_binding": binding,
        "hash_binding_note": (
            "Cached ingest index match/mismatch only; not a live byte read or watcher freshness pass."
        ),
        "registry_error_excerpt": row.get("registry_error"),
        "active_generation": row.get("active_generation"),
        "projection_state": projection_state,
        "fail_closed": True,
        "classification": classification,
    }, None


def gap_to_by_source_row(gap: dict[str, Any], job_info: dict[str, Any]) -> dict[str, Any]:
    state = gap["projection_state"]
    if state not in {"issue", "unknown"}:
        state = "issue"
    if job_info.get("fail_closed") and state != "unknown":
        state = "issue"
    return {
        "file": Path(gap["source"]).name,
        "source": gap["source"],
        "state": state,
        "phase": "registry_coverage_gap",
        "updated_at": None,
        "clock_state": "unavailable",
        "_epoch": 0,
        "reason": gap.get("registry_error_excerpt")
        or "registry FAILED/NEEDS_REVIEW without reconciled global ledger projection",
        "quality_state": str(gap.get("registry_state", ""))[:80],
        "resolution": "",
        "reconciliation_reason": "registry_coverage_reconciled",
        "registry_coverage_gap": True,
        "hash_binding": gap.get("hash_binding"),
        "library_presence": gap.get("library_presence"),
        "latest_job": job_info,
    }


def merge_registry_gaps_into_by_source(
    by_source: dict[str, dict[str, Any]],
    *,
    generations_db: Path,
    jobs_db: Path | None,
    lib_root: Path | None,
    control_excluded: set[str],
    cohort_policy: dict[str, dict[str, Any]] | None = None,
    ingest_path_digests: dict[str, str] | None = None,
    control_meta: dict[str, Any] | None = None,
    cohort_meta: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    now = time.monotonic() if now is None else now
    cohort_policy = cohort_policy or {}
    (
        terminal,
        jobs_map,
        path_snapshot,
        freshness,
        db_available,
        parse_errors,
        jobs_query_error,
        collection_key_filtered,
    ) = _SNAPSHOT.get(
        generations_db=generations_db,
        jobs_db=jobs_db,
        lib_root=lib_root,
        sources_needed=set(by_source),
        now=now,
    )
    gaps: list[dict[str, Any]] = []
    appended = 0
    upgraded = 0
    unknown_count = 0
    preserved_owner = 0
    already_represented = 0
    suppressed_by_policy = 0

    for row in terminal:
        if not row.get("source"):
            continue
        src = row["source"]
        path_info = path_snapshot.get(src) or {"presence": "unknown", "library_realpath": None}
        gap, suppress_reason = build_gap_row(
            row,
            path_info=path_info,
            control_excluded=control_excluded,
            cohort_policy=cohort_policy,
            ingest_path_digests=ingest_path_digests,
        )
        if gap is None:
            if suppress_reason:
                suppressed_by_policy += 1
            continue
        job_info = latest_job_assessment(jobs_map.get(src))
        gap["latest_job"] = job_info
        gaps.append(gap)

        if src in by_source:
            existing = by_source[src]
            if _row_owner_preserved(existing):
                preserved_owner += 1
                gap["owner_preserved"] = True
                continue
            if existing.get("state") == "issue" and existing.get("registry_coverage_gap"):
                already_represented += 1
                gap["already_represented"] = True
                continue
            if existing.get("state") == "issue" and not existing.get("registry_coverage_gap"):
                already_represented += 1
                gap["already_represented"] = True
                continue
            reg_terminal = row.get("registry_state") in ("FAILED", "NEEDS_REVIEW")
            masked = existing.get("state") in {"complete", "unknown"} and not existing.get(
                "registry_coverage_gap"
            )
            if reg_terminal and masked and gap.get("fail_closed"):
                by_source[src] = gap_to_by_source_row(gap, job_info)
                upgraded += 1
                if by_source[src]["state"] == "unknown":
                    unknown_count += 1
            continue

        by_source[src] = gap_to_by_source_row(gap, job_info)
        appended += 1
        if by_source[src]["state"] == "unknown":
            unknown_count += 1

    return {
        "schema": "argus.registry_coverage_in_ingest.v8r2-viewer-postimage",
        "registry_coverage_gaps": gaps,
        "registry_coverage_gap_count": len(gaps),
        "registry_coverage_appended_to_by_source": appended,
        "registry_coverage_upgraded_in_by_source": upgraded,
        "registry_coverage_owner_preserved": preserved_owner,
        "registry_coverage_already_represented": already_represented,
        "registry_coverage_known_policy_exclusions": suppressed_by_policy,
        "registry_coverage_unknown_count": unknown_count,
        "registry_generations_db_available": db_available,
        "registry_sql_parse_errors": parse_errors,
        "registry_collection_key_filtered": collection_key_filtered,
        "registry_jobs_query_error": jobs_query_error,
        "snapshot_freshness": freshness,
        "snapshot_cache_ttl_seconds": REGISTRY_SNAPSHOT_TTL_SECONDS,
        "snapshot_wal_included_in_db_identity": True,
        "foreground_sha_all_documents": False,
        "hash_binding_policy": "cached_ingest_index_only_not_byte_proof",
        **(control_meta or {}),
        **(cohort_meta or {}),
    }


def apply_registry_coverage_to_overview_counts(
    rows: list[dict[str, Any]],
    *,
    malformed: int,
    coverage_meta: dict[str, Any],
) -> dict[str, Any]:
    unknown_row = sum(r.get("state") == "unknown" for r in rows)
    attention = sum(r.get("state") == "issue" for r in rows)
    partial_reasons: list[str] = []
    if malformed:
        partial_reasons.append("malformed_ledger_records")
    if unknown_row:
        partial_reasons.append("unknown_row_states")
    if not coverage_meta.get("registry_generations_db_available"):
        partial_reasons.append("registry_generations_db_missing")
    if coverage_meta.get("registry_sql_parse_errors"):
        partial_reasons.append("registry_sql_parse_errors")
    if coverage_meta.get("registry_jobs_query_error"):
        partial_reasons.append("registry_jobs_query_error")
    if coverage_meta.get("control_available") is False:
        partial_reasons.append("control_json_unavailable")
    if coverage_meta.get("cohort_policy_available") is False:
        partial_reasons.append("backlog_cohort_unavailable")
    if coverage_meta.get("registry_coverage_owner_preserved", 0) > 0:
        partial_reasons.append("registry_gaps_owner_preserved")
    known_exclusions = coverage_meta.get("registry_coverage_known_policy_exclusions", 0)

    return {
        "attention_count": attention,
        "unknown_record_count": unknown_row,
        "ledger_partial": bool(partial_reasons),
        "ledger_partial_reasons": partial_reasons,
        "registry_coverage_known_policy_exclusions": known_exclusions,
    }


def reset_snapshot_cache_for_tests() -> None:
    _SNAPSHOT._key = None
    _SNAPSHOT._built_at = 0.0
    _SNAPSHOT._path_snapshot = {}
