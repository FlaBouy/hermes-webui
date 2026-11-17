"""NR31 — fail-closed validated cohort / merged-selection load for candidate RNR hooks."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any

COHORT_SCHEMA = "argus.native-recovery-cohort.v1"
COHORT_MAX_BYTES = 1 << 20
MERGED_MAX_BYTES = 2 << 20
MERGED_BASENAME = ".merged-selection.json"
COHORT_BASENAME = "native-recovery-cohort.json"

POINTER_COHORT_FILE_SHA256 = (
    "d798419898d147747a79c1d79145d4e57bccf9457100c973d44af159c93dbb5c"
)
POINTER_COHORT_FILE_BYTES = 1_048_420
BASE_PROJECTION_COMPACT_SHA256 = (
    "c07034027037fef21bdfff2b6ac3a84359193a27ac5ee8572a1348f26f49f27d"
)
BASE_PROJECTION_COMPACT_BYTES = 1_048_208
BASE_SOURCE_COUNT = 226
MERGED_SOURCE_COUNT = 228

APPROVED_MERGED_FILE_SHA256 = (
    "7f8f36a43b5c7958caa564093edbce1147dd882bed5062a11f0b8513b28cb6ce"
)
APPROVED_MERGED_FILE_BYTES = 1_104_352

SIDEcar_SCHEMA = "argus.nine-revisions-native-recovery-cohort.v1"
SIDEcar_BASENAME = "nine-revisions-native-recovery-cohort-r26.json"
POINTER_KEY = "nr26_ext"
INSTALLED_RNR_SHA256 = "8b37c8666ae2c3268748f21423873e9a8204b5625aa82ce5434314e0d8d39512"

PINNED_SOURCE_HASHES = frozenset(
    {
        "2490029a990c8bc08844eac7f9e6b44d5404e14cf453d0cdfc9f7f219cd049b6",
        "8533f44c03d1543e02ccd6e037e7e04d8a7b673ab03b745073f0f83d83afe919",
    }
)

TOP_LEVEL_EXEMPT_FROM_EQUALITY = frozenset({"sources", "raster_assets"})


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _assert_regular_nonsymlink_file(path: Path, *, max_bytes: int) -> bytes:
    if not path.is_file():
        raise ValueError(f"nr31_missing_file:{path.name}")
    if path.is_symlink():
        raise ValueError(f"nr31_symlink_forbidden:{path.name}")
    st = path.stat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"nr31_not_regular_file:{path.name}")
    if st.st_size > max_bytes:
        raise ValueError(f"nr31_file_too_large:{path.name}:{st.st_size}")
    raw = path.read_bytes()
    if len(raw) != st.st_size:
        raise ValueError(f"nr31_size_read_mismatch:{path.name}")
    return raw


def _compact_cohort_bytes(doc: dict[str, Any]) -> bytes:
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _validate_sidecar_doc(side: dict[str, Any]) -> None:
    if side.get("schema") != SIDEcar_SCHEMA:
        raise ValueError("nr31_sidecar_schema_invalid")
    if side.get("installed_review_native_recovery_sha256") != INSTALLED_RNR_SHA256:
        raise ValueError("nr31_sidecar_installed_native_sha_mismatch")
    sources = side.get("sources") or {}
    if len(sources) != 2:
        raise ValueError("nr31_sidecar_source_count_not_two")
    hashes = {entry.get("source_hash") for entry in sources.values()}
    if hashes != set(PINNED_SOURCE_HASHES):
        raise ValueError("nr31_sidecar_pinned_hashes_invalid")


def _project_base_without_pointer(doc: dict[str, Any]) -> dict[str, Any]:
    if POINTER_KEY not in doc:
        raise ValueError("nr31_pointer_key_missing_on_cohort")
    projected = json.loads(json.dumps(doc))
    projected.pop(POINTER_KEY, None)
    return projected


def _validate_on_disk_pointer_cohort(review_root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    cohort_path = review_root / COHORT_BASENAME
    raw = _assert_regular_nonsymlink_file(cohort_path, max_bytes=COHORT_MAX_BYTES)
    if sha256_bytes(raw) != POINTER_COHORT_FILE_SHA256:
        raise ValueError("nr31_cohort_file_sha256_not_d798")
    if len(raw) != POINTER_COHORT_FILE_BYTES:
        raise ValueError("nr31_cohort_file_byte_count")
    doc = json.loads(raw.decode("utf-8"))
    if doc.get("schema") != COHORT_SCHEMA:
        raise ValueError("nr31_cohort_schema_invalid")
    side_path = review_root / SIDEcar_BASENAME
    side_raw = _assert_regular_nonsymlink_file(side_path, max_bytes=COHORT_MAX_BYTES)
    side = json.loads(side_raw.decode("utf-8"))
    _validate_sidecar_doc(side)
    side_compact = _compact_cohort_bytes(side)
    side_sha = sha256_bytes(side_compact)
    pointer = doc.get(POINTER_KEY)
    if not isinstance(pointer, dict):
        raise ValueError("nr31_pointer_metadata_missing")
    if pointer.get("p") != SIDEcar_BASENAME or pointer.get("s") != SIDEcar_SCHEMA:
        raise ValueError("nr31_pointer_metadata_invalid")
    if pointer.get("sha") != side_sha:
        raise ValueError("nr31_sidecar_sha_drift_vs_pointer")
    projected = _project_base_without_pointer(doc)
    base_compact = _compact_cohort_bytes(projected)
    if len(base_compact) != BASE_PROJECTION_COMPACT_BYTES:
        raise ValueError("nr31_base_projection_byte_count")
    if sha256_bytes(base_compact) != BASE_PROJECTION_COMPACT_SHA256:
        raise ValueError("nr31_base_projection_not_c070")
    base_sources = projected.get("sources") or {}
    if len(base_sources) != BASE_SOURCE_COUNT:
        raise ValueError(f"nr31_base_source_count:{len(base_sources)}")
    return doc, projected, side


def _sidecar_new_source_satisfied(merged_entry: dict[str, Any], side_entry: dict[str, Any]) -> bool:
    if merged_entry.get("source_hash") != side_entry.get("source_hash"):
        return False
    sir = side_entry.get("sir")
    if sir:
        review_name = merged_entry.get("sir") or merged_entry.get("source_image_review")
        if review_name != sir:
            return False
    sir_sha = side_entry.get("sir_sha")
    if sir_sha:
        review_sha = merged_entry.get("sir_sha") or merged_entry.get("source_image_review_sha256")
        if review_sha != sir_sha:
            return False
    for flag in ("srp_v1", "rv1", "staged_rotated_vertical_repair_v1"):
        if side_entry.get(flag) is not None and merged_entry.get(flag) != side_entry.get(flag):
            return False
    return True


def _validate_merged_semantics(merged: dict[str, Any], base: dict[str, Any], side: dict[str, Any]) -> None:
    if merged.get("schema") != COHORT_SCHEMA:
        raise ValueError("nr31_merged_schema_invalid")
    if POINTER_KEY in merged:
        raise ValueError("nr31_merged_must_not_contain_nr26_ext")
    merged_keys = set(merged.keys())
    base_keys = set(base.keys())
    unknown = merged_keys - base_keys
    if unknown:
        raise ValueError(f"nr31_merged_unknown_top_level:{sorted(unknown)}")
    for key in base_keys:
        if key in TOP_LEVEL_EXEMPT_FROM_EQUALITY:
            continue
        if merged.get(key) != base.get(key):
            raise ValueError(f"nr31_merged_top_field_drift:{key}")
    base_sources = base.get("sources") or {}
    merged_sources = merged.get("sources") or {}
    for path_str, entry in base_sources.items():
        if path_str not in merged_sources:
            raise ValueError("nr31_merged_missing_base_source")
        if merged_sources[path_str] != entry:
            raise ValueError("nr31_merged_base_source_modified")
    side_sources = side.get("sources") or {}
    for path_str, side_entry in side_sources.items():
        if path_str not in merged_sources:
            raise ValueError("nr31_merged_missing_new_source")
        merged_entry = merged_sources[path_str]
        if not _sidecar_new_source_satisfied(merged_entry, side_entry):
            raise ValueError("nr31_merged_new_source_sidecar_field_drift")
    expected_paths = set(base_sources) | set(side_sources)
    if set(merged_sources.keys()) != expected_paths:
        raise ValueError("nr31_merged_third_source_or_missing_path")
    if len(merged_sources) != MERGED_SOURCE_COUNT:
        raise ValueError(f"nr31_merged_source_count:{len(merged_sources)}")
    base_raster = base.get("raster_assets") or {}
    merged_raster = merged.get("raster_assets") or {}
    for key, value in base_raster.items():
        if key not in merged_raster:
            raise ValueError("nr31_merged_raster_missing_old_key")
        if merged_raster[key] != value:
            raise ValueError("nr31_merged_raster_old_value_modified")


def _load_validated_merged(review_root: Path, base: dict[str, Any], side: dict[str, Any]) -> dict[str, Any]:
    merged_path = review_root / MERGED_BASENAME
    if not merged_path.exists():
        raise ValueError("nr31_merged_expected_but_missing")
    raw = _assert_regular_nonsymlink_file(merged_path, max_bytes=MERGED_MAX_BYTES)
    if len(raw) != APPROVED_MERGED_FILE_BYTES:
        raise ValueError("nr31_merged_byte_count")
    if sha256_bytes(raw) != APPROVED_MERGED_FILE_SHA256:
        raise ValueError("nr31_merged_file_sha256_not_approved")
    merged = json.loads(raw.decode("utf-8"))
    _validate_merged_semantics(merged, base, side)
    return merged


def load_validated_selection(review_root: str | Path) -> dict[str, Any]:
    """Return merged selection when present (validated); else validated on-disk pointer cohort doc."""
    root = Path(review_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("nr31_review_root_not_directory")
    _cohort_doc, base, side = _validate_on_disk_pointer_cohort(root)
    merged_path = root / MERGED_BASENAME
    if merged_path.exists() or merged_path.is_symlink():
        if merged_path.is_symlink():
            raise ValueError("nr31_merged_symlink_forbidden")
        return _load_validated_merged(root, base, side)
    return _cohort_doc


def assert_approved_merged_bytes(raw: bytes) -> None:
    if len(raw) != APPROVED_MERGED_FILE_BYTES:
        raise ValueError("nr31_staged_merged_byte_count")
    if sha256_bytes(raw) != APPROVED_MERGED_FILE_SHA256:
        raise ValueError("nr31_staged_merged_sha256")
