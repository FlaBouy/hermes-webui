"""Pinned native bitmap decode evidence — no caller boolean bypass."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from PIL import Image

from ccitt_paint_metadata_r22 import image_object_metadata
from source_bitmap_binding_r23 import compare_with_decode_parms


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_pinned_decode_evidence(
    *,
    bitmap_row: dict,
    pdfium_png: Path,
    pdfimages_png: Path,
    embedded_obj,
) -> tuple[bool, dict[str, Any]]:
    """Re-open pinned PNGs and re-run decode/paint compare; fail if files or pixels disagree."""
    details: dict[str, Any] = {}
    if not pdfium_png.is_file() or not pdfimages_png.is_file():
        return False, {"reason": "missing_pinned_png", "pdfium": str(pdfium_png), "pdfimages": str(pdfimages_png)}
    pdfium_sha = sha256_file(pdfium_png)
    pop_sha = sha256_file(pdfimages_png)
    details["pdfium_png_sha256"] = pdfium_sha
    details["pdfimages_png_sha256"] = pop_sha
    prov = bitmap_row.get("pdfium_provenance") or {}
    if prov.get("output_sha256") and prov["output_sha256"] != pdfium_sha:
        return False, {**details, "reason": "pdfium_png_hash_changed_since_pin"}
    meta = image_object_metadata(embedded_obj)
    ok, stats = compare_with_decode_parms(pdfium_png, pdfimages_png, meta=meta)
    details["decode_stats"] = stats
    details["decode_ok"] = ok
    if not ok:
        return False, {**details, "reason": stats.get("reason") or "decode_compare_failed"}
    return True, details


def root_all56_receipt_binding(
    semantics_entry: dict,
    *,
    identity: str,
    source_hash: str,
    all56_index_path: Path | None = None,
) -> tuple[bool, str | None, dict]:
    if not semantics_entry:
        return False, "missing_semantics", {}
    if not semantics_entry.get("reviewed_at"):
        return False, "missing_reviewed_at", {}
    prov = semantics_entry.get("viewer_image_provenance") or {}
    png_path = prov.get("png_path")
    png_sha = prov.get("png_sha256")
    receipt_sha = prov.get("receipt_sha256")
    index_sha = prov.get("index_sha256")
    if semantics_entry.get("identity") and str(semantics_entry["identity"]) != str(identity):
        return False, "root_semantics_identity_mismatch", prov
    if not png_sha or not receipt_sha:
        return False, "incomplete_root_provenance", prov
    if png_path:
        p = Path(png_path)
        if p.is_file() and sha256_file(p) != png_sha:
            return False, "root_viewer_png_sha_mismatch", prov
    if all56_index_path and all56_index_path.is_file() and index_sha:
        if sha256_file(all56_index_path) != index_sha:
            return False, "root_all56_index_sha_mismatch", prov
    return True, None, {
        "identity": identity,
        "source_hash": source_hash,
        "reviewed_at": semantics_entry.get("reviewed_at"),
        "png_sha256": png_sha,
        "receipt_sha256": receipt_sha,
        "index_sha256": index_sha,
    }
