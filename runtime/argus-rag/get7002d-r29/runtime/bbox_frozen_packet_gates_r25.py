"""Frozen bbox packet binding + geometric glyph coverage (no html char-length shortcut)."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any


def _norm(s: str) -> str:
    import review_native_recovery as rnr

    return rnr.norm(s or "")


def frozen_mismatch_fingerprint(mismatches: list[dict]) -> str:
    rows = []
    for m in mismatches:
        b = m.get("bbox") or {}
        rows.append((m.get("native"), tuple(sorted(b.items()))))
    payload = json.dumps(sorted(rows), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def collect_bbox_mismatches_no_repairs(pdf_path: str, page_index: int) -> list[dict]:
    from collect_word_mismatches_r23 import collect_final_mismatches

    c = collect_final_mismatches(
        pdf_path,
        page_index,
        exporter="bbox",
        unique_glyph_assignment=False,
        vertical_glyph_assignment=False,
        oblique_glyph_assignment=False,
    )
    return list(c["mismatches"])


def packet_region_mismatch_fingerprint(regions: list[dict]) -> str:
    mismatches = []
    for r in regions:
        if (r.get("poppler_native_text") or "") != (r.get("pdfium_independent_region") or ""):
            mismatches.append({"native": r.get("poppler_native_text"), "bbox": r.get("poppler_bbox") or {}})
    return frozen_mismatch_fingerprint(mismatches)


def geometric_bbox_glyph_coverage(bbox_page_text: str, required_literals: set[str]) -> tuple[bool, list[str]]:
    """Every receipted Poppler-native literal must appear in current bbox page text (normalized)."""
    missing = []
    whole = _norm(bbox_page_text)
    for lit in required_literals:
        if not lit:
            continue
        if _norm(lit) not in whole:
            missing.append(lit)
    return len(missing) == 0, missing


def held_page_bbox_gates(
    *,
    pdf_path: str,
    page_num: int,
    packet_regions: list[dict],
    receipts_by_id: dict[str, dict],
    bbox_page_text: str,
) -> dict[str, Any]:
    current = collect_bbox_mismatches_no_repairs(pdf_path, page_num - 1)
    cur_fp = frozen_mismatch_fingerprint(current)
    pkt_fp = packet_region_mismatch_fingerprint(packet_regions)
    required = {
        rec.get("accepted_literal")
        for rid, rec in receipts_by_id.items()
        if rec.get("pdf_page") == page_num and rec.get("accepted_literal")
    }
    geo_ok, missing = geometric_bbox_glyph_coverage(bbox_page_text, required)
    return {
        "mismatch_fingerprint_match": cur_fp == pkt_fp,
        "current_mismatch_fingerprint": cur_fp,
        "packet_mismatch_fingerprint": pkt_fp,
        "geometric_bbox_glyph_coverage": geo_ok,
        "missing_literals_in_bbox_text": missing,
        "gates_ok": cur_fp == pkt_fp and geo_ok,
    }
