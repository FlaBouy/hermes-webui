"""Bounded additive native-recovery cohort supplement loader (live file bytes unchanged)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

SUPPLEMENT_BASENAME = "get7002d-exact-source-cohort-r27.json"
SUPPLEMENT_SCHEMA = "cursor-rag-pdf.get7002d-exact-source-cohort-supplement-r27.v1"
GET7002D_SH = "ef7e71559c470af2c71ac88d4973de564d0ee322989805644ddcb0cc4d343569"
COHORT_SCHEMA = "argus.native-recovery-cohort.v1"
COHORT_CAP_BYTES = 1024 * 1024


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(p: Path) -> str:
    return sha256_bytes(p.read_bytes())


def validate_supplement_doc(sup: dict) -> None:
    if sup.get("schema") != SUPPLEMENT_SCHEMA:
        raise ValueError("supplement_schema_mismatch")
    for path_str, entry in (sup.get("sources") or {}).items():
        if entry.get("source_hash") != GET7002D_SH:
            raise ValueError(f"supplement_source_hash_not_get7002d:{path_str}")
        if not Path(path_str).is_absolute():
            raise ValueError("supplement_source_path_not_absolute")


def load_base_cohort_bytes(review_root: Path) -> bytes:
    base_path = review_root / "native-recovery-cohort.json"
    if not base_path.is_file() or base_path.is_symlink():
        raise ValueError("missing_base_cohort")
    data = base_path.read_bytes()
    if len(data) > COHORT_CAP_BYTES:
        raise ValueError("base_cohort_exceeds_cap")
    base = json.loads(data.decode("utf-8"))
    if base.get("schema") != COHORT_SCHEMA:
        raise ValueError("base_cohort_schema_invalid")
    return data


def merge_supplement_into_selection(base: dict[str, Any], supplement: dict[str, Any]) -> dict[str, Any]:
    validate_supplement_doc(supplement)
    merged = json.loads(json.dumps(base))  # deep copy
    sources = dict(merged.get("sources") or {})
    for path_str, entry in (supplement.get("sources") or {}).items():
        if path_str in sources:
            existing = sources[path_str]
            if existing.get("source_hash") != entry.get("source_hash"):
                raise ValueError("supplement_source_hash_conflict")
            continue
        sources[path_str] = entry
    merged["sources"] = sources
    for key in ("manual_source_fidelity_decision", "literal_region_review"):
        if key in supplement and key not in merged:
            merged[key] = supplement[key]
    return merged


def load_merged_selection_in_memory(review_root: Path) -> dict[str, Any] | None:
    sup_path = review_root / SUPPLEMENT_BASENAME
    if not sup_path.is_file():
        return None
    base = json.loads(load_base_cohort_bytes(review_root).decode("utf-8"))
    supplement = json.loads(sup_path.read_text(encoding="utf-8"))
    return merge_supplement_into_selection(base, supplement)


def cohort_entry_for_pdf(review_root: Path, pdf_path: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    merged = load_merged_selection_in_memory(review_root)
    if merged is None:
        base = json.loads(load_base_cohort_bytes(review_root).decode("utf-8"))
        entry = (base.get("sources") or {}).get(str(Path(pdf_path).resolve()))
        return (base, entry) if entry else None
    entry = (merged.get("sources") or {}).get(str(Path(pdf_path).resolve()))
    if not entry:
        return None
    return merged, entry
