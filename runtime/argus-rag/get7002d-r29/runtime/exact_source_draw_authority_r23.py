"""Authoritative staged draw records vs proposed preserved-asset bindings."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


def sha256_file(p: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def authoritative_record_from_staged_draw(draw: dict, *, source_hash: str) -> dict[str, Any]:
    m = draw.get("matrix") or draw.get("ctm")
    if not m or len(m) != 6:
        raise ValueError("invalid_draw_matrix")
    w = int(draw["width"])
    h = int(draw["height"])
    return {
        "source_hash": source_hash,
        "pdf_page": int(draw["pdf_page"]),
        "source_stream_sha256": str(draw["source_stream_sha256"]),
        "object_identity": draw.get("identity"),
        "page_image_do_ordinal": draw.get("page_image_do_ordinal"),
        "ctm": [float(v) for v in m],
        "clip_rect": [0.0, 0.0, float(w), float(h)],
        "draw_width_pt": float(w),
        "draw_height_pt": float(h),
        "resource": draw.get("resource"),
        "form_path": draw.get("form_path"),
    }


def _float_eq(a: float, b: float, *, ulp: int = 4) -> bool:
    if not (math.isfinite(a) and math.isfinite(b)):
        return False
    return abs(a - b) <= ulp * max(math.ulp(a), math.ulp(b), 1e-9)


def compare_proposed_to_authoritative(
    proposed: dict,
    authoritative: dict,
) -> tuple[bool, str | None]:
    if proposed.get("source_hash") != authoritative.get("source_hash"):
        return False, "source_hash_mismatch"
    if int(proposed.get("pdf_page", -1)) != int(authoritative.get("pdf_page", -2)):
        return False, "pdf_page_mismatch"
    if proposed.get("source_stream_sha256") != authoritative.get("source_stream_sha256"):
        return False, "source_stream_sha256_mismatch"
    pc = proposed.get("ctm")
    ac = authoritative.get("ctm")
    if not isinstance(pc, (list, tuple)) or not isinstance(ac, (list, tuple)) or len(pc) != 6 or len(ac) != 6:
        return False, "invalid_ctm"
    for a, b in zip(pc, ac):
        if not _float_eq(float(a), float(b)):
            return False, "ctm_mismatch_vs_authoritative_source"
    if int(proposed.get("draw_width_pt")) != int(authoritative.get("draw_width_pt")):
        return False, "draw_width_mismatch"
    if int(proposed.get("draw_height_pt")) != int(authoritative.get("draw_height_pt")):
        return False, "draw_height_mismatch"
    pr = proposed.get("clip_rect")
    ar = authoritative.get("clip_rect")
    if isinstance(pr, (list, tuple)) and isinstance(ar, (list, tuple)) and len(pr) == 4 and len(ar) == 4:
        for a, b in zip(pr, ar):
            if not _float_eq(float(a), float(b)):
                return False, "clip_rect_mismatch"
    elif pr != ar:
        return False, "clip_rect_mismatch"
    return True, None


def load_staged_stencil_draws(stencil_path: Path) -> dict[str, dict]:
    doc = json.loads(stencil_path.read_text(encoding="utf-8"))
    by_identity = {}
    for d in doc.get("draws") or []:
        ident = d.get("identity")
        if ident:
            by_identity[str(ident)] = d
    return by_identity


def root_semantics_for_identity(semantics_path: Path, identity: str) -> dict | None:
    if not semantics_path.is_file():
        return None
    doc = json.loads(semantics_path.read_text(encoding="utf-8"))
    return (doc.get("semantics") or {}).get(identity)
