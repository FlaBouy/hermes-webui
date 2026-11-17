"""Exact-source proof v25: fresh PDF authority vs preserved candidate + pinned decode + Root all56."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdf_source_draw_authority_r25 import compare_preserved_to_pdf_authority
from pinned_decode_evidence_r25 import root_all56_receipt_binding, verify_pinned_decode_evidence


PROPOSAL_ID = "cursor-rag-pdf-exact-source-draw-bitmap-r25.v1"


@dataclass
class ExactSourceProofResult:
    proposal_id: str
    exact_source_proof_pass: bool
    pdf_authority_match: bool
    pinned_decode_verified: bool
    root_visual_bound: bool
    fail_reason: str | None
    details: dict[str, Any]


def verify_exact_source_proof(
    *,
    preserved_binding: dict,
    pdf_authority_binding: dict,
    bitmap_row: dict,
    pdfium_png: Path,
    pdfimages_png: Path,
    embedded_obj,
    semantics_entry: dict,
    identity: str,
    source_hash: str,
    all56_index_path: Path | None,
) -> ExactSourceProofResult:
    ok, err = compare_preserved_to_pdf_authority(preserved_binding, pdf_authority_binding)
    if not ok:
        return ExactSourceProofResult(
            proposal_id=PROPOSAL_ID,
            exact_source_proof_pass=False,
            pdf_authority_match=False,
            pinned_decode_verified=False,
            root_visual_bound=False,
            fail_reason=err,
            details={"preserved": preserved_binding, "authority": pdf_authority_binding},
        )
    dec_ok, dec_details = verify_pinned_decode_evidence(
        bitmap_row=bitmap_row,
        pdfium_png=pdfium_png,
        pdfimages_png=pdfimages_png,
        embedded_obj=embedded_obj,
    )
    if not dec_ok:
        return ExactSourceProofResult(
            proposal_id=PROPOSAL_ID,
            exact_source_proof_pass=False,
            pdf_authority_match=True,
            pinned_decode_verified=False,
            root_visual_bound=False,
            fail_reason=dec_details.get("reason"),
            details=dec_details,
        )
    r_ok, r_err, r_bind = root_all56_receipt_binding(
        semantics_entry,
        identity=identity,
        source_hash=source_hash,
        all56_index_path=all56_index_path,
    )
    if not r_ok:
        return ExactSourceProofResult(
            proposal_id=PROPOSAL_ID,
            exact_source_proof_pass=False,
            pdf_authority_match=True,
            pinned_decode_verified=True,
            root_visual_bound=False,
            fail_reason=r_err,
            details={"decode": dec_details, "root": r_bind},
        )
    return ExactSourceProofResult(
        proposal_id=PROPOSAL_ID,
        exact_source_proof_pass=True,
        pdf_authority_match=True,
        pinned_decode_verified=True,
        root_visual_bound=True,
        fail_reason=None,
        details={"decode": dec_details, "root_binding": r_bind},
    )
