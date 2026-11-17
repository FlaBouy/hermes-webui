"""Strict nested Form qualified_source_image_placements (R17 staged runtime)."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

_LANE = Path(__file__).resolve().parents[2]
if str(_LANE / "lib") not in sys.path:
    sys.path.insert(0, str(_LANE / "lib"))

from staged_nested_form_recovery import enumerate_staged_form_nested_draws  # noqa: E402
from staged_xobject_resolve import resolve_xobject_for_draw  # noqa: E402

from mixed_dct_extensions import mixed_settings_signature_dct_v5  # noqa: E402


def _profile_page_modes(expected):
    stencil_v4 = bool(expected) and all(
        d.get("_profile_schema") == "argus.source-stencil-images.v4" for d in expected
    )
    mixed_v5 = bool(expected) and all(
        d.get("_profile_schema") == "argus.source-mixed-images.v5" for d in expected
    )
    mixed_page = any(d.get("_profile_schema") == "argus.source-mixed-images.v5" for d in expected)
    stencil_page = any(d.get("_profile_schema") == "argus.source-stencil-images.v4" for d in expected)
    if not (stencil_v4 or mixed_v5 or (mixed_page and stencil_page)):
        raise ValueError("Unsupported mixed stencil/DCT page profile in nested candidate")
    return mixed_page and stencil_page


def _match_pdfium_object(
    available,
    *,
    matrix,
    record,
    asset_identity,
    equivalence_contract,
):
    objects = [
        o
        for o in available
        if all(abs(a - b) < 0.001 for a, b in zip(matrix, o.get_matrix().get()))
    ]
    if len(objects) == 1:
        return objects[0]
    by_identity = []
    for o in available:
        bitmap = o.get_bitmap()
        try:
            pil = bitmap.to_pil().convert("RGB").copy()
        finally:
            bitmap.close()
        if asset_identity(pil) == record["identity"]:
            by_identity.append(o)
    if len(by_identity) == 1:
        return by_identity[0]
    if len(by_identity) > 1:
        raise ValueError("Source image placement ambiguous")
    if equivalence_contract and equivalence_contract.get("status") == "qualified":
        raise ValueError("Equivalence contract present but pdfium placement unresolved")
    raise ValueError("Source image placement ambiguous")


def qualified_source_image_placements_nested(
    original,
    image_objects,
    expected,
    reviews,
    source_identity,
    *,
    argus_module,
    equivalence_by_identity=None,
):
    if not image_objects or not expected:
        raise ValueError("Source image draw coverage missing")
    _profile_page_modes(expected)

    asset_identity = argus_module.asset_identity
    stencil_settings_signature = argus_module.stencil_settings_signature
    mixed_settings_signature_v5 = argus_module.mixed_settings_signature_v5
    verify_mixed_source_format_v5 = argus_module.verify_mixed_source_format_v5

    draws, walk_err, _meta = enumerate_staged_form_nested_draws(original)
    if walk_err:
        raise ValueError(f"Nested form walk failed: {walk_err}")
    if len(draws) != len(expected):
        raise ValueError("Nested draw count differs from profile")

    remaining = list(expected)
    available = list(image_objects)
    approved = []
    unreviewed = False
    equivalence_by_identity = equivalence_by_identity or {}

    for draw in sorted(draws, key=lambda d: d["page_image_do_ordinal"]):
        matrix = tuple(draw["matrix"])
        stream_sha = draw["source_stream_sha256"]
        matches = [
            d
            for d in remaining
            if d["draw_kind"] == "xobject"
            and d.get("resource") == draw.get("resource")
            and tuple(d["matrix"]) == matrix
            and d["source_stream_sha256"] == stream_sha
        ]
        if len(matches) != 1:
            matches = [
                d
                for d in remaining
                if d["draw_kind"] == "xobject"
                and d["source_stream_sha256"] == stream_sha
                and tuple(d["matrix"]) == matrix
            ]
        if len(matches) != 1:
            raise ValueError("Source image draw/profile mismatch")
        record = matches[0]
        remaining.remove(record)
        rec_mixed = record.get("_profile_schema") == "argus.source-mixed-images.v5"
        rec_stencil = record.get("_profile_schema") == "argus.source-stencil-images.v4"

        obj = resolve_xobject_for_draw(original, draw)

        if rec_stencil or rec_mixed:
            if rec_mixed and obj.get("/ImageMask"):
                raise ValueError("Mixed source mask not qualified")
            if obj.get("/Subtype") != "/Image":
                raise ValueError("Unqualified source image subtype")
            if rec_mixed and any(k in obj for k in ["/Mask", "/SMask", "/Decode"]):
                raise ValueError("Unqualified mixed source image/mask/decode")
            if rec_stencil and any(k in obj for k in ["/Mask", "/SMask"]):
                raise ValueError("Unqualified stencil source image/mask/decode")
            bpc = int(obj["/BitsPerComponent"])
            width, height = int(obj["/Width"]), int(obj["/Height"])
            data = obj.get_data()
            if rec_mixed and record.get("source_format") in {"gray", "cmyk"}:
                settings_signature = mixed_settings_signature_dct_v5(obj)
            elif rec_mixed:
                settings_signature = mixed_settings_signature_v5(original, obj, False)
            else:
                settings_signature = stencil_settings_signature(original, obj, False)
        else:
            raise ValueError("Unsupported profile schema in nested candidate")

        if rec_mixed:
            verify_mixed_source_format_v5(original, obj, False, record)
        if (record["width"], record["height"]) != (width, height) or record["bpc"] != bpc:
            raise ValueError("Source image geometry mismatch")
        if hashlib.sha256(data).hexdigest() != record["source_stream_sha256"]:
            raise ValueError("Source image bytes changed")
        if settings_signature != record["source_settings_sha256"]:
            raise ValueError("Source image settings changed")

        equiv = equivalence_by_identity.get(record["identity"])
        image_object = _match_pdfium_object(
            available,
            matrix=matrix,
            record=record,
            asset_identity=asset_identity,
            equivalence_contract=equiv,
        )
        available.remove(image_object)

        bitmap = image_object.get_bitmap()
        try:
            image = bitmap.to_pil().convert("RGB").copy()
        finally:
            bitmap.close()
        pdfium_ident = asset_identity(image)
        if pdfium_ident != record["identity"]:
            if not (equiv and equiv.get("status") == "qualified" and equiv.get("pdfium_pixel_identity") == pdfium_ident):
                raise ValueError("Source decoded pixel identity changed")

        review = reviews.get(record["identity"])
        if (
            not review
            or review.get("source_scope") != [source_identity]
            or review.get("semantic_state")
            not in {"reviewed_source_example", "reviewed_source_example_with_limitations"}
        ):
            unreviewed = True
            continue
        if review.get("reviewer_kind") not in {
            "codex_visual_asset_review",
            "root_literal_visual_preservation",
        }:
            raise ValueError("Source image semantic review provenance invalid")
        if not isinstance(review.get("text"), str) or not review["text"].strip():
            raise ValueError("Source image semantic review incomplete")
        limitations = review.get("source_limitations", [])
        if not isinstance(limitations, list) or any(not isinstance(v, str) for v in limitations):
            raise ValueError("Source image limitations invalid")
        approved.append(
            dict(
                identity=record["identity"],
                text=review["text"],
                bounds=image_object.get_bounds(),
                source_limitations=limitations,
                reviewed_at=review["reviewed_at"],
            )
        )

    if remaining or available:
        raise ValueError("Source image coverage incomplete")
    if unreviewed:
        missing = [d["identity"][:12] for d in expected if reviews.get(d["identity"]) is None][:5]
        raise ValueError(
            f"Source image semantic review missing for one or more assets (sample missing ids: {missing})"
        )
    return approved


def apply_to_argus_module(argus_module) -> None:
    argus_module.qualified_source_image_placements = (
        lambda orig, objs, exp, rev, sid: qualified_source_image_placements_nested(
            orig, objs, exp, rev, sid, argus_module=argus_module
        )
    )
