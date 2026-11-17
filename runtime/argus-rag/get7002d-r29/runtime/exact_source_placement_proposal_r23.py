"""Exact-source placement proof: compare to authoritative PDF draw + decoded bitmap + Root receipt."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from PIL import Image

from exact_source_draw_authority_r23 import compare_proposed_to_authoritative


PROPOSAL_ID = "cursor-rag-pdf-exact-source-draw-bitmap-r23.v2"


@dataclass
class ExactSourceProofResult:
    proposal_id: str
    exact_source_proof_pass: bool
    authoritative_binding_match: bool
    exact_bitmap_match: bool
    root_visual_bound: bool
    fail_reason: str | None
    details: dict[str, Any]


def _rgba_sha(img: Image.Image) -> str:
    rgba = img.convert("RGBA")
    return hashlib.sha256(rgba.tobytes()).hexdigest()


def verify_exact_source_proof(
    *,
    proposed_binding: dict,
    authoritative_binding: dict,
    pdfium_decoded: Image.Image,
    poppler_decoded: Image.Image,
    root_visual_receipt: dict | None,
    native_bitmap_decode_verified: bool = False,
) -> ExactSourceProofResult:
    ok, err = compare_proposed_to_authoritative(proposed_binding, authoritative_binding)
    if not ok:
        return ExactSourceProofResult(
            proposal_id=PROPOSAL_ID,
            exact_source_proof_pass=False,
            authoritative_binding_match=False,
            exact_bitmap_match=False,
            root_visual_bound=False,
            fail_reason=err,
            details={"proposed": proposed_binding, "authoritative": authoritative_binding},
        )
    if pdfium_decoded.size != poppler_decoded.size:
        return ExactSourceProofResult(
            proposal_id=PROPOSAL_ID,
            exact_source_proof_pass=False,
            authoritative_binding_match=True,
            exact_bitmap_match=False,
            root_visual_bound=False,
            fail_reason="decoded_size_mismatch",
            details={"pdfium_size": pdfium_decoded.size, "poppler_size": poppler_decoded.size},
        )
    p_sha = _rgba_sha(pdfium_decoded)
    o_sha = _rgba_sha(poppler_decoded)
    exact_bitmap = native_bitmap_decode_verified or (p_sha == o_sha)
    root_bound = bool(root_visual_receipt and root_visual_receipt.get("reviewed_at"))
    if root_visual_receipt and root_visual_receipt.get("source_hash"):
        if root_visual_receipt["source_hash"] != authoritative_binding.get("source_hash"):
            return ExactSourceProofResult(
                proposal_id=PROPOSAL_ID,
                exact_source_proof_pass=False,
                authoritative_binding_match=True,
                exact_bitmap_match=exact_bitmap,
                root_visual_bound=False,
                fail_reason="root_receipt_source_hash_mismatch",
                details={},
            )
    if not exact_bitmap:
        return ExactSourceProofResult(
            proposal_id=PROPOSAL_ID,
            exact_source_proof_pass=False,
            authoritative_binding_match=True,
            exact_bitmap_match=False,
            root_visual_bound=root_bound,
            fail_reason="decoded_bitmap_mismatch",
            details={"pdfium_rgba_sha256": p_sha, "poppler_rgba_sha256": o_sha},
        )
    if not root_bound:
        return ExactSourceProofResult(
            proposal_id=PROPOSAL_ID,
            exact_source_proof_pass=False,
            authoritative_binding_match=True,
            exact_bitmap_match=True,
            root_visual_bound=False,
            fail_reason="missing_root_visual_receipt",
            details={},
        )
    return ExactSourceProofResult(
        proposal_id=PROPOSAL_ID,
        exact_source_proof_pass=True,
        authoritative_binding_match=True,
        exact_bitmap_match=True,
        root_visual_bound=True,
        fail_reason=None,
        details={
            "pdfium_rgba_sha256": p_sha,
            "poppler_rgba_sha256": o_sha,
            "native_bitmap_decode_verified": native_bitmap_decode_verified,
            "authoritative_binding": authoritative_binding,
        },
    )


# --- mutation helpers for tests ---
def mutation_translate_ctm(binding: dict, *, dx: float = 12.0, dy: float = 0.0) -> dict:
    out = dict(binding)
    ctm = list(out["ctm"])
    ctm[4] = float(ctm[4]) + dx
    ctm[5] = float(ctm[5]) + dy
    out["ctm"] = ctm
    return out


def mutation_clip_rect(binding: dict) -> dict:
    out = dict(binding)
    c = list(out["clip_rect"])
    c[2] = float(c[2]) - 5
    out["clip_rect"] = c
    return out


def mutation_draw_dimensions(binding: dict) -> dict:
    out = dict(binding)
    out["draw_width_pt"] = float(out["draw_width_pt"]) + 1
    return out


def mutation_swap_stream(binding: dict, other_stream_sha: str) -> dict:
    out = dict(binding)
    out["source_stream_sha256"] = other_stream_sha
    return out


def mutation_wrong_source_hash(binding: dict) -> dict:
    out = dict(binding)
    out["source_hash"] = "0" * 64
    return out


def mutation_omit_draw_field(binding: dict, field: str) -> dict:
    out = dict(binding)
    out.pop(field, None)
    return out


def mutation_erased_label(img: Image.Image) -> Image.Image:
    from PIL import ImageDraw

    out = img.copy()
    w, h = out.size
    d = ImageDraw.Draw(out)
    d.rectangle([0, 0, min(40, w), min(20, h)], fill=(255, 255, 255))
    return out
