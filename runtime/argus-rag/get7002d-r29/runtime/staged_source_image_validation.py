"""Honest staged source-image review validation (offline; not production Argus)."""
from __future__ import annotations

import collections
import hashlib
from pathlib import Path

STAGED_MECHANICAL_REVIEWER = "cursor_staged_mechanical_decode_profile"
GET7002D_SOURCE_HASH = "ef7e71559c470af2c71ac88d4973de564d0ee322989805644ddcb0cc4d343569"
ALLOWED_REVIEWER_KINDS = {
    STAGED_MECHANICAL_REVIEWER,
    "codex_independent_source_image_decode_review",
}


def validate_staged_mechanical_source_image_review(path, review, *, asset_identity, source_hash, validate_mixed_page_evidence_v5, validate_stencil_draw_v4, validate_mixed_draw_v5):
    if review.get("profile_generation") in {
        "cursor-rag-pdf-get7002d-r19-coherent-decode",
        "cursor-rag-pdf-get7002d-r20-matched-poppler-placement",
        "cursor-rag-pdf-get7002d-r21-provenance-placement",
        "cursor-rag-pdf-get7002d-r22-faithful-qualification",
    }:
        import sys

        lane = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(lane / "lib"))
        from staged_source_image_validation_r19 import validate_staged_r19_mechanical_source_image_review

        return validate_staged_r19_mechanical_source_image_review(
            path,
            review,
            asset_identity=asset_identity,
            source_hash=source_hash,
            validate_mixed_page_evidence_v5=validate_mixed_page_evidence_v5,
            validate_stencil_draw_v4=validate_stencil_draw_v4,
            validate_mixed_draw_v5=validate_mixed_draw_v5,
        )
    if review.get("schema") not in {
        "argus.source-stencil-images.v4",
        "argus.source-mixed-images.v5",
    }:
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
        for key in ["decoded", "independent"]:
            name = asset[key]
            file = root / name
            if Path(name).name != name or file.is_symlink() or source_hash(file) != asset[key + "_sha256"]:
                raise ValueError("Source image evidence changed or escaped")
            with Image.open(file) as image:
                if asset_identity(image) != identity:
                    raise ValueError("Independent source image pixels differ")
    from pypdf import PdfReader

    if len(PdfReader(path).pages) != review["page_count"]:
        raise ValueError("Source image page count changed")
    if review["schema"] == "argus.source-mixed-images.v5":
        validate_mixed_page_evidence_v5(review, root)
    pages = collections.defaultdict(list)
    for draw in review["draws"]:
        number = draw["pdf_page"]
        if review["schema"] in {"argus.source-stencil-images.v4", "argus.source-mixed-images.v5"}:
            if (
                type(number) is not int
                or not 1 <= number <= review["page_count"]
                or draw["identity"] not in identities
                or draw["draw_kind"] not in {"inline", "xobject"}
            ):
                raise ValueError("Invalid stencil source image draw")
            (validate_mixed_draw_v5 if review["schema"] == "argus.source-mixed-images.v5" else validate_stencil_draw_v4)(draw)
            draw["_profile_schema"] = review["schema"]
        pages[number - 1].append(draw)
    if set(d["identity"] for d in review["draws"]) != identities:
        raise ValueError("Source image asset coverage incomplete")
    return dict(pages)
