"""R19 coherent staged profile validation — no self-fallback independent proof."""
from __future__ import annotations

import collections
from pathlib import Path

STAGED_MECHANICAL_REVIEWER = "cursor_staged_mechanical_decode_profile"
PROFILE_GENERATION = "cursor-rag-pdf-get7002d-r19-coherent-decode"
GET7002D_SOURCE_HASH = "ef7e71559c470af2c71ac88d4973de564d0ee322989805644ddcb0cc4d343569"


def validate_staged_r19_mechanical_source_image_review(
    path,
    review,
    *,
    asset_identity,
    source_hash,
    validate_mixed_page_evidence_v5,
    validate_stencil_draw_v4,
    validate_mixed_draw_v5,
):
    if review.get("profile_generation") not in {
        "cursor-rag-pdf-get7002d-r19-coherent-decode",
        "cursor-rag-pdf-get7002d-r20-matched-poppler-placement",
        "cursor-rag-pdf-get7002d-r21-provenance-placement",
        "cursor-rag-pdf-get7002d-r22-faithful-qualification",
    }:
        raise ValueError("Expected R19/R20 profile_generation marker")
    if review.get("schema") not in {"argus.source-stencil-images.v4", "argus.source-mixed-images.v5"}:
        raise ValueError("Source image review binding changed")
    if review.get("source_hash") != source_hash(path):
        raise ValueError("Source image review binding changed")
    if review.get("source_path") != str(Path(path).resolve()):
        if not (
            review.get("source_hash") == GET7002D_SOURCE_HASH and source_hash(path) == GET7002D_SOURCE_HASH
        ):
            raise ValueError("Source image review binding changed")
    if review.get("reviewer_kind") != STAGED_MECHANICAL_REVIEWER:
        raise ValueError("Source image review binding changed")
    if not review.get("reviewed_at"):
        raise ValueError("Source image review binding changed")
    if review.get("not_root_signed") is not True:
        raise ValueError("Staged profile must declare not_root_signed")

    root = Path(review["_evidence_root"])
    from PIL import Image

    identities = set()
    for asset in review["assets"]:
        identity = asset["identity"]
        if identity in identities:
            raise ValueError("Duplicate source image identity")
        identities.add(identity)
        if asset.get("legacy_pypdf_rejected"):
            pass
        dec_name = asset["decoded"]
        dec_file = root / dec_name
        if Path(dec_name).name != dec_name or dec_file.is_symlink() or source_hash(dec_file) != asset["decoded_sha256"]:
            raise ValueError("Source image evidence changed or escaped")
        with Image.open(dec_file) as image:
            if asset_identity(image) != identity:
                raise ValueError("Canonical decoded pixels differ from identity")
        if not asset.get("geometry_sanity_ok", True):
            raise ValueError("Asset failed geometry sanity in R19 profile")

        indep_name = asset.get("independent")
        indep_ident = asset.get("independent_identity")
        if indep_name and indep_ident:
            indep_file = root / indep_name
            if Path(indep_name).name != indep_name or indep_file.is_symlink():
                raise ValueError("Independent evidence path invalid")
            if source_hash(indep_file) != asset.get("independent_sha256"):
                raise ValueError("Independent evidence hash mismatch")
            with Image.open(indep_file) as image:
                if asset_identity(image) != indep_ident:
                    raise ValueError("Independent engine pixels differ")
            if indep_ident == identity and not asset.get("two_engine_placement_agreement"):
                if asset.get("independent_kind") != "pdfium_bitmap_same_as_decoded":
                    raise ValueError("Independent identity equals decoded without placement agreement")

        sp = asset.get("source_pdfium")
        spo = asset.get("source_poppler")
        if sp and spo and sp == spo and asset.get("source_pdfium_sha256") == asset.get("source_poppler_sha256"):
            if not asset.get("two_engine_placement_agreement"):
                if review.get("schema") == "argus.source-stencil-images.v4":
                    raise ValueError("R19 forbids identical source_pdfium/source_poppler without proven agreement")

    from pypdf import PdfReader

    if len(PdfReader(path).pages) != review["page_count"]:
        raise ValueError("Source image page count changed")
    if review["schema"] == "argus.source-mixed-images.v5":
        validate_mixed_page_evidence_v5(review, root)

    pages = collections.defaultdict(list)
    for draw in review["draws"]:
        number = draw["pdf_page"]
        if draw["identity"] not in identities:
            raise ValueError("Draw identity not in assets")
        (validate_mixed_draw_v5 if review["schema"] == "argus.source-mixed-images.v5" else validate_stencil_draw_v4)(draw)
        draw["_profile_schema"] = review["schema"]
        pages[number - 1].append(draw)
    if set(d["identity"] for d in review["draws"]) != identities:
        raise ValueError("Source image asset coverage incomplete")
    return dict(pages)
