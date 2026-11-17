"""Mechanical gates for isolated whole-doc admission (not Root semantic authorization)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from layout_sources import sha256_file
from nine_revisions_exact_paint_proof import is_pinned_nine_revisions_source, reopen_packet_paint_proof
from root_nine_paint_operator_review import verify_pinned_library_pdf

NR = Path(__file__).resolve().parents[1]
EVIDENCE = NR / "evidence"


def _sandbox_registry_root() -> Path | None:
    root = os.environ.get("ARGUS_REVIEW_STATE_DIR")
    if not root:
        return None
    reg = Path(root)
    return reg if reg.is_dir() else None


def evidence_packet_path_for_pdf(pdf: Path) -> Path:
    slug = pdf.name.replace(".pdf", "")
    reg = _sandbox_registry_root()
    if reg is not None:
        candidate = (
            reg / "closure" / "nine-revisions-evidence" / slug / "source-image-review-packet.json"
        )
        if candidate.is_file():
            return candidate
    return EVIDENCE / slug / "source-image-review" / "source-image-review-packet.json"


def _load_root_paint_review_entry(source_hash: str) -> dict[str, Any]:
    reg = _sandbox_registry_root()
    candidates: list[Path] = []
    if reg is not None:
        candidates.extend(
            [
                reg / "work" / "root-nine-paint-operator-review.json",
                reg / "root-nine-paint-operator-review.json",
                reg / "closure" / "root-evidence" / "root-nine-paint-operator-review.json",
            ]
        )
    candidates.append(NR / "work" / "root-nine-paint-operator-review.json")
    for path in candidates:
        if not path.is_file():
            continue
        doc = json.loads(path.read_bytes().decode("utf-8"))
        if doc.get("schema") != "cursor-rag-infra.root-nine-paint-operator-review.v1":
            continue
        entry = (doc.get("sources") or {}).get(source_hash)
        if entry is None:
            raise ValueError("root_paint_review_missing_source_hash")
        return entry
    raise FileNotFoundError("root_paint_review_not_found_in_closure")


def mechanical_paint_proof_complete(pdf: Path) -> tuple[bool, str | None, dict[str, Any]]:
    try:
        verify_pinned_library_pdf(pdf)
    except ValueError as exc:
        return False, str(exc), {}

    packet_path = evidence_packet_path_for_pdf(pdf)
    if not packet_path.is_file():
        return False, "mechanical_evidence_packet_missing", {}
    packet = json.loads(packet_path.read_bytes().decode("utf-8"))
    if sha256_file(pdf) != packet.get("source_hash"):
        return False, "live_source_hash_mismatch_vs_packet", {}

    try:
        per_source_review = _load_root_paint_review_entry(packet["source_hash"])
    except (FileNotFoundError, ValueError) as exc:
        return False, f"root_paint_review_invalid:{exc}", {}

    ok, err, detail = reopen_packet_paint_proof(pdf, packet, root_paint_review=per_source_review)
    detail["full_paint_proof_complete_reopened"] = ok
    detail["evidence_packet_path"] = str(packet_path)
    if not ok:
        return False, err or "reopened_paint_proof_failed", detail
    if packet.get("production_promotion_authorized") is True:
        return False, "production_promotion_not_authorized", detail
    return True, None, detail


def combine_staged_admission(
    *,
    validate_manifest_admitted: bool,
    validate_error: str | None,
    pdf: Path,
    cohort_entry: dict[str, Any],
) -> tuple[bool, str | None, dict[str, Any]]:
    detail: dict[str, Any] = {
        "validate_manifest_admitted": validate_manifest_admitted,
        "root_semantic_decision_not_machine_admission": True,
        "production_promotion_authorized": False,
        "pinned_exact_source_only": is_pinned_nine_revisions_source(sha256_file(pdf)),
    }
    if not validate_manifest_admitted:
        detail["admission_blocker"] = validate_error or "validate_manifest_not_ready"
        return False, detail["admission_blocker"], detail

    paint_ok, paint_err, paint_detail = mechanical_paint_proof_complete(pdf)
    detail.update(paint_detail)
    if not paint_ok:
        detail["admission_blocker"] = paint_err
        return False, paint_err, detail

    if cohort_entry.get("production_promotion_authorized") is True:
        detail["admission_blocker"] = "production_promotion_not_authorized_in_cohort"
        return False, detail["admission_blocker"], detail

    detail["admission_blocker"] = None
    return True, None, detail
