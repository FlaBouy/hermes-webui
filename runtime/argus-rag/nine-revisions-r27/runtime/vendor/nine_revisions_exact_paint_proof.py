"""Conservative per-Do qualification for Root-pinned nine-revisions Library PDFs only."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from root_nine_paint_operator_review import (
    PINNED_LIBRARY,
    extgstate_allowed_for_nine_revisions,
    verify_live_pdf_matches_root_review,
)
from source_image_inventory import PaintedDraw, walk_painted_draws
from pypdf import PdfReader


def is_pinned_nine_revisions_source(source_hash: str) -> bool:
    return source_hash in PINNED_LIBRARY


def exact_source_paint_blockers_at_do(tracker, *, image_mask: bool) -> list[str]:
    """Fail closed on operators Root requires us to hold if they appear on an image Do."""
    blockers = list(tracker.image_paint_blockers(image_mask=image_mask))
    s = tracker.state
    if s.pending_clip_rule is not None:
        blockers.append("pending_clip_path_at_do")
    if s.clip_active:
        blockers.append("active_clip_path_at_do")
    return sorted(set(blockers))


def qualify_pinned_source_paint_from_walk(
    pdf: Path,
    *,
    source_hash: str,
    root_paint_review: dict[str, Any],
) -> tuple[bool, str | None, dict[str, Any]]:
    if not is_pinned_nine_revisions_source(source_hash):
        return False, "source_not_in_narrow_paint_profile", {}
    verify_live_pdf_matches_root_review(pdf, root_paint_review)
    ok_gs, gs_err = extgstate_allowed_for_nine_revisions(root_paint_review.get("extgstate_resources") or {})
    if not ok_gs:
        return False, gs_err, {}
    absent = root_paint_review.get("root_observed_absent_operators") or {}
    for op, count in absent.items():
        if count != 0:
            return False, f"root_absent_operator_present:{op}:{count}", {}
    reader = PdfReader(str(pdf))
    draws, meta = walk_painted_draws(reader, 0)
    blocked = [d for d in draws if d.paint_proof_blockers_at_draw]
    detail = {
        "pinned_exact_source": True,
        "painted_draw_count": len(draws),
        "draws_with_blockers": len(blocked),
        "root_paint_review_schema": root_paint_review.get("schema"),
        "inventory_full_paint_proof_supported": meta.full_paint_proof_supported,
    }
    if blocked:
        detail["sample_blockers"] = blocked[0].paint_proof_blockers_at_draw[:5]
        return False, "image_draw_paint_blockers_present", detail
    if not meta.full_paint_proof_supported:
        return False, "inventory_paint_proof_not_supported", detail
    return True, None, detail


def reopen_packet_paint_proof(
    pdf: Path,
    packet: dict[str, Any],
    *,
    root_paint_review: dict[str, Any],
) -> tuple[bool, str | None, dict[str, Any]]:
    """Do not trust summary booleans; re-pin hash/path and re-walk."""
    if packet.get("source_hash") != root_paint_review.get("source_hash"):
        return False, "packet_source_hash_mismatch", {}
    if str(pdf.resolve()) != packet.get("source_path"):
        return False, "packet_source_path_mismatch", {}
    return qualify_pinned_source_paint_from_walk(
        pdf,
        source_hash=packet["source_hash"],
        root_paint_review=root_paint_review,
    )
