"""Load Root authoritative all-116 literal review index + batch receipts."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from root_literal_region_receipt_r23 import SCHEMA as RECEIPT_SCHEMA, load_receipt_batches


INDEX_SCHEMA = "cursor-rag-pdf.get7002d-root-all116-literal-review-index.v1"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_evidence_path(review_root: Path, ref: str | Path) -> Path:
    from registry_cohort_r29 import resolve_registry_path

    p = Path(ref)
    name = p.name
    if name == "packet.json":
        candidate = review_root / "get7002d-evidence/six-page-mismatch-packet.json"
        if candidate.is_file():
            return candidate.resolve()
    candidate = review_root / "get7002d-evidence" / name
    if candidate.is_file():
        return candidate.resolve()
    if p.is_absolute() and p.is_file():
        return p.resolve()
    if not p.is_absolute():
        return resolve_registry_path(review_root, ref)
    raise ValueError(f"unrelocatable_absolute_path:{ref}")


def load_authoritative_index(path: Path, *, review_root: Path | None = None) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("reviewer") != "Root":
        raise ValueError("index_not_root_reviewed")
    root = review_root or path.parent
    expected_packet_sha = doc.get("packet_sha256")
    packet_path = _resolve_evidence_path(root, doc["packet_path"])
    if not packet_path.is_file():
        raise ValueError("packet_missing")
    if sha256_file(packet_path) != expected_packet_sha:
        raise ValueError("packet_sha256_mismatch")
    batch_paths: list[Path] = []
    total_regions = 0
    for batch in doc.get("receipts") or []:
        bp = _resolve_evidence_path(root, batch["path"])
        if not bp.is_file():
            raise ValueError(f"batch_missing:{bp}")
        got = sha256_file(bp)
        if batch.get("sha256") and got != batch["sha256"]:
            raise ValueError(f"batch_sha256_mismatch:{bp.name}")
        batch_paths.append(bp)
        total_regions += int(batch.get("regions") or 0)
    if total_regions != 116:
        raise ValueError(f"expected_116_regions_got_{total_regions}")
    receipts_by_id = load_receipt_batches(batch_paths)
    if len(receipts_by_id) != 116:
        raise ValueError(f"distinct_region_ids_{len(receipts_by_id)}_not_116")
    return {
        "index": doc,
        "packet_path": packet_path,
        "packet_sha256": expected_packet_sha,
        "batch_paths": batch_paths,
        "receipts_by_id": receipts_by_id,
        "limitations": list(doc.get("limitations") or []),
    }


def html_exporter_uncovered_after_bbox_review(
    pdf_path: str,
    held_pages: list[int],
    *,
    receipts_by_id: dict[str, dict],
    packet_regions: list[dict],
) -> list[dict]:
    """Html-only mismatch glyphs not corroborated by bbox packet + Root receipt (fail-closed report)."""
    import sys

    lane = Path(__file__).resolve().parents[1]
    if str(lane / "lib") not in sys.path:
        sys.path.insert(0, str(lane / "lib"))
    from collect_word_mismatches_r23 import collect_final_mismatches

    receipted_native = {
        (rec.get("pdf_page"), rec.get("poppler_native_text"))
        for rec in receipts_by_id.values()
        if rec.get("accepted_literal") == rec.get("poppler_native_text")
    }
    receipted_literals_by_page: dict[int, set[str]] = {}
    for rec in receipts_by_id.values():
        if rec.get("accepted_literal") == rec.get("poppler_native_text"):
            receipted_literals_by_page.setdefault(int(rec["pdf_page"]), set()).add(rec["accepted_literal"])
    uncovered: list[dict] = []
    for page_num in held_pages:
        html = collect_final_mismatches(
            pdf_path,
            page_num - 1,
            exporter="html",
            unique_glyph_assignment=False,
            vertical_glyph_assignment=False,
            oblique_glyph_assignment=False,
        )
        bbox = collect_final_mismatches(
            pdf_path,
            page_num - 1,
            exporter="bbox",
            unique_glyph_assignment=False,
            vertical_glyph_assignment=False,
            oblique_glyph_assignment=False,
        )
        bbox_natives = {m.get("native") for m in bbox["mismatches"]}
        for mm in html["mismatches"]:
            native = mm.get("native") or ""
            if (page_num, native) in receipted_native:
                continue
            if native in bbox_natives:
                continue
            page_literals = receipted_literals_by_page.get(page_num) or set()
            if native and any(native in lit or lit in native for lit in page_literals):
                continue
            uncovered.append(
                {
                    "pdf_page": page_num,
                    "poppler_native_text": native,
                    "reason": "html_exporter_mismatch_not_in_bbox_packet_or_receipt",
                }
            )
    return uncovered
