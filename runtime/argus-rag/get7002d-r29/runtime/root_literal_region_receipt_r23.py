"""Root literal region receipts — source-render corroboration (Poppler-native), not pdfium text."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any


SCHEMA = "cursor-rag-pdf.get7002d-root-literal-region-receipt-r23.v1"
PACKET_SCHEMA = "cursor-rag-pdf.get7002d-six-page-mismatch-regions-r23.v1"


def receipt_digest(receipt: dict) -> str:
    payload = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def region_needs_receipt(region: dict) -> bool:
    if region.get("error"):
        return True
    native = region.get("poppler_native_text")
    pdfium = region.get("pdfium_independent_region")
    if native is None:
        return False
    return native != pdfium


def source_native_resolved(receipt: dict) -> bool:
    """Resolved when Root accepts source-native literal corroborated by both engine crops."""
    if receipt.get("limitation"):
        return False
    accepted = receipt.get("accepted_literal")
    if accepted is None:
        return False
    if accepted != receipt.get("poppler_native_text"):
        return False
    if not receipt.get("actual_both_engine_images_viewed"):
        return False
    return True


def unresolved_after_receipt(receipt: dict) -> bool:
    return not source_native_resolved(receipt)


def _resolve_receipt_asset_path(review_root: Path | None, ref: str) -> Path:
    p = Path(ref)
    if review_root is not None:
        if not p.is_absolute():
            return (review_root / p).resolve()
        crop = review_root / "get7002d-evidence/region-crops" / p.name
        if crop.is_file():
            return crop.resolve()
        ev = review_root / "get7002d-evidence" / p.name
        if ev.is_file():
            return ev.resolve()
    if p.is_absolute() and p.is_file():
        return p.resolve()
    return p


def validate_receipt_crop_provenance(
    receipt: dict,
    region: dict,
    *,
    packet_sha256: str | None = None,
    review_root: Path | None = None,
) -> tuple[bool, str | None]:
    if packet_sha256 and receipt.get("packet_sha256") != packet_sha256:
        return False, "packet_sha256_mismatch"
    if not receipt.get("actual_both_engine_images_viewed"):
        return False, "both_engine_images_not_viewed"
    rc = region.get("region_crops") or {}
    rr = receipt.get("region_crops") or {}
    for engine in ("poppler", "pdfium"):
        rce = rc.get(engine) or {}
        rre = rr.get(engine) or {}
        if rre.get("sha256") != rce.get("sha256"):
            return False, f"crop_sha256_mismatch_{engine}"
        rpath = rre.get("path")
        if rpath:
            p = _resolve_receipt_asset_path(review_root, rpath)
            if not p.is_file():
                return False, f"crop_missing_{engine}"
            if rre.get("sha256") and sha256_file(p) != rre["sha256"]:
                return False, f"crop_file_sha256_mismatch_{engine}"
    rb = receipt.get("poppler_bbox") or {}
    pb = region.get("poppler_bbox") or {}
    if pb and rb:
        for k in ("xMin", "xMax", "yMin", "yMax"):
            if k in rb and k in pb and str(rb[k]) != str(pb[k]):
                return False, "poppler_bbox_mismatch"
    return True, None


def validate_region_receipt(
    receipt: dict,
    *,
    region: dict,
    source_hash: str,
    packet_schema: str,
    packet_sha256: str | None = None,
    allow_slot_prefilled: bool = False,
    review_root: Path | None = None,
) -> tuple[bool, str | None]:
    if receipt.get("schema") != SCHEMA:
        return False, "wrong_schema"
    if receipt.get("source_hash") != source_hash:
        return False, "source_hash_mismatch"
    if receipt.get("region_id") != region.get("region_id"):
        return False, "region_id_mismatch"
    if receipt.get("pdf_page") != region.get("pdf_page"):
        return False, "pdf_page_mismatch"
    if receipt.get("poppler_native_text") != region.get("poppler_native_text"):
        return False, "poppler_native_text_changed"
    if receipt.get("pdfium_independent_at_receipt") != region.get("pdfium_independent_region"):
        return False, "pdfium_independent_changed_since_packet"
    reviewed_at = receipt.get("reviewed_at")
    if not reviewed_at:
        return False, "missing_reviewed_at"
    try:
        datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
    except ValueError:
        return False, "invalid_reviewed_at"
    accepted = receipt.get("accepted_literal")
    limitation = receipt.get("limitation")
    if accepted is None and not limitation:
        return False, "need_accepted_literal_or_limitation"
    if accepted is not None and limitation:
        return False, "accepted_and_limitation_both_set"
    if receipt.get("packet_schema") != packet_schema:
        return False, "packet_schema_mismatch"
    slot = region.get("root_transcription_slot") or {}
    if slot.get("reviewed_at") and not allow_slot_prefilled:
        return False, "slot_already_filled_in_packet"
    ok, err = validate_receipt_crop_provenance(
        receipt, region, packet_sha256=packet_sha256, review_root=review_root
    )
    if not ok:
        return False, err
    return True, None


def merge_receipt_into_region(region: dict, receipt: dict, *, packet_sha256: str | None = None) -> dict:
    ok, err = validate_region_receipt(
        receipt,
        region=region,
        source_hash=receipt["source_hash"],
        packet_schema=receipt["packet_schema"],
        packet_sha256=packet_sha256,
        allow_slot_prefilled=True,
    )
    if not ok:
        raise ValueError(err)
    out = dict(region)
    pdfium_observed = region.get("pdfium_independent_region")
    out["root_transcription_slot"] = {
        "policy": "Root source-image literal; Poppler-native corroborated when both crops agree.",
        "reviewed_at": receipt["reviewed_at"],
        "accepted_literal": receipt.get("accepted_literal"),
        "limitation": receipt.get("limitation"),
        "pdfium_exporter_observed": pdfium_observed,
        "pdfium_text_exporter_failed": pdfium_observed != receipt.get("poppler_native_text"),
        "source_native_accepted": receipt.get("accepted_literal"),
        "actual_both_engine_images_viewed": receipt.get("actual_both_engine_images_viewed"),
        "receipt_digest": receipt_digest(receipt),
        "resolved": source_native_resolved(receipt),
        "unresolved": unresolved_after_receipt(receipt),
    }
    return out


def load_receipt_batches(paths: list[Path]) -> dict[str, dict]:
    by_id: dict[str, dict] = {}
    for path in paths:
        if not path.is_file():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("schema") != SCHEMA and doc.get("receipts"):
            pass
        for rec in doc.get("receipts") or []:
            rid = rec.get("region_id")
            if rid:
                if rid in by_id:
                    raise ValueError(f"duplicate_receipt_region_id:{rid}")
                by_id[rid] = rec
    return by_id


def packet_regions_by_page(packet: dict) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for pp in packet.get("packet_pages") or []:
        pnum = int(pp["pdf_page"])
        out[pnum] = list(pp.get("regions") or [])
    return out


def page_receipt_coverage(
    regions: list[dict],
    receipts_by_id: dict[str, dict],
    *,
    source_hash: str,
    packet_schema: str,
    packet_sha256: str | None = None,
    review_root: Path | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    resolved = 0
    need = 0
    for region in regions:
        rid = region["region_id"]
        if not region_needs_receipt(region):
            continue
        need += 1
        rec = receipts_by_id.get(rid)
        if not rec:
            errors.append(f"{rid}:missing_receipt")
            continue
        ok, err = validate_region_receipt(
            rec,
            region=region,
            source_hash=source_hash,
            packet_schema=packet_schema,
            packet_sha256=packet_sha256,
            review_root=review_root,
        )
        if not ok:
            errors.append(f"{rid}:{err}")
            continue
        if source_native_resolved(rec):
            resolved += 1
        else:
            errors.append(f"{rid}:limitation_or_unaccepted")
    return {
        "regions_needing_receipt": need,
        "regions_resolved": resolved,
        "complete": need > 0 and resolved == need and not errors,
        "errors": errors,
    }


def page_mismatch_resolved(
    regions: list[dict],
    receipts_by_id: dict[str, dict],
    *,
    source_hash: str,
    packet_schema: str,
    packet_sha256: str | None = None,
    review_root: Path | None = None,
) -> tuple[bool, list[str]]:
    cov = page_receipt_coverage(
        regions,
        receipts_by_id,
        source_hash=source_hash,
        packet_schema=packet_schema,
        packet_sha256=packet_sha256,
        review_root=review_root,
    )
    return cov["complete"], cov["errors"]
