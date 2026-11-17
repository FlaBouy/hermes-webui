"""Isolated-only Argus validator/placement extensions for nine-revisions layout sources."""
from __future__ import annotations

import collections
import math
import re
from pathlib import Path
from typing import Any, Callable

from argus_source_image_v5_convert import NINE_REVISIONS_PROFILE


def _matrix_close(a: tuple[float, ...], b: tuple[float, ...], tol: float = 0.001) -> bool:
    return all(abs(x - y) < tol for x, y in zip(a, b, strict=True))


def validate_nine_revisions_draw_v5(draw: dict[str, Any]) -> None:
    if (
        type(draw.get("width")) is not int
        or type(draw.get("height")) is not int
        or not 0 < draw["width"] <= 10000
        or not 0 < draw["height"] <= 10000
        or type(draw.get("bpc")) is not int
        or not isinstance(draw.get("matrix"), (list, tuple))
        or len(draw["matrix"]) != 6
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in draw["matrix"])
        or not re.fullmatch(r"[0-9a-f]{64}", draw.get("source_settings_sha256", ""))
        or not re.fullmatch(r"[0-9a-f]{64}", draw.get("source_stream_sha256", ""))
    ):
        raise ValueError("Invalid nine-revisions mixed source geometry or byte binding")
    fmt = draw.get("source_format")
    if fmt == "stencil":
        if draw["bpc"] != 1 or draw.get("colorspace_family") not in ("None", None):
            raise ValueError("Invalid stencil source format")
    elif fmt == "gray":
        if draw["bpc"] not in (1, 8):
            raise ValueError("Unqualified mixed gray source format")
    elif fmt == "indexed":
        if draw["bpc"] not in (4, 8) or draw.get("colorspace_family") not in ("/Indexed", "/ICCBased"):
            raise ValueError("Unqualified mixed indexed source format")
        if type(draw.get("palette_hival")) is not int or not re.fullmatch(
            r"[0-9a-f]{64}", draw.get("source_palette_sha256", "")
        ):
            raise ValueError("Indexed palette binding missing")
    else:
        raise ValueError("Unknown mixed source format")


def validate_nine_revisions_source_image_review(path: str | Path, review: dict[str, Any], *, asset_identity) -> dict[int, list[dict[str, Any]]]:
    if review is None:
        return {}
    if review.get("nine_revisions_profile") != NINE_REVISIONS_PROFILE:
        raise ValueError("Not a nine-revisions isolated profile review")
    from pypdf import PdfReader

    from layout_sources import sha256_file as local_sha256

    if (
        review.get("schema") != "argus.source-mixed-images.v5"
        or review.get("source_path") != str(Path(path).resolve())
        or review.get("source_hash") != local_sha256(Path(path))
        or review.get("reviewer_kind") != "codex_independent_source_image_decode_review"
        or not review.get("reviewed_at")
    ):
        raise ValueError("Source image review binding changed")
    root = Path(review["_evidence_root"])
    from PIL import Image

    identities: set[str] = set()
    for asset in review["assets"]:
        identity = asset["identity"]
        if identity in identities:
            raise ValueError("Duplicate source image identity")
        identities.add(identity)
        for key in ("decoded", "independent", "source_pdfium", "source_poppler"):
            name = asset[key]
            file = root / name
            if Path(name).name != name or file.is_symlink() or local_sha256(file) != asset[key + "_sha256"]:
                raise ValueError("Source image evidence changed or escaped")
        for key in ("decoded", "independent"):
            with Image.open(root / asset[key]) as image:
                if asset_identity(image) != identity:
                    raise ValueError("Independent source image pixels differ")
    if len(PdfReader(str(path)).pages) != review["page_count"]:
        raise ValueError("Source image page count changed")
    pages: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    for draw in review["draws"]:
        number = draw["pdf_page"]
        if (
            type(number) is not int
            or not 1 <= number <= review["page_count"]
            or draw["identity"] not in identities
            or draw["draw_kind"] not in {"inline", "xobject"}
        ):
            raise ValueError("Invalid mixed source image draw")
        validate_nine_revisions_draw_v5(draw)
        ps = draw.get("paint_state_at_draw") or {}
        if draw.get("paint_proof_qualified") is False or ps.get("paint_proof_qualified") is False:
            raise ValueError("Source image draw paint proof not qualified")
        blockers = draw.get("paint_proof_blockers_at_draw") or ps.get("paint_proof_blockers_at_draw") or []
        if blockers:
            raise ValueError(f"Source image draw paint proof blocked:{blockers[0]}")
        draw["_profile_schema"] = review["schema"]
        draw["nine_revisions_profile"] = review.get("nine_revisions_profile")
        pages[number - 1].append(draw)
    if {d["identity"] for d in review["draws"]} != identities:
        raise ValueError("Source image asset coverage incomplete")
    return dict(pages)


def nine_revisions_verify_mixed_format(original, settings, inline, record) -> None:
    """Relaxed verify for pinned nine-revisions assets (Mask/ICCBased indexed/stencil ImageMask)."""
    import hashlib

    if inline:
        if record.get("source_format") == "stencil" and settings.get("/IM"):
            return
        cs = settings.get("/CS")
        bpc = int(settings.get("/BPC", 1))
    else:
        if settings.get("/ImageMask") and record.get("source_format") == "stencil":
            return
        if settings.get("/SMask"):
            raise ValueError("Unsupported transparency:SMask")
        if "/Decode" in settings and not record.get("has_decode"):
            raise ValueError("Unexpected Decode without reviewed draw binding")
        if "/Mask" in settings and not record.get("has_mask"):
            raise ValueError("Unexpected Mask without reviewed draw binding")
        cs = settings.get("/ColorSpace")
        bpc = int(settings.get("/BitsPerComponent", 1))
    if record.get("source_format") == "indexed":
        cs_obj = cs.get_object() if hasattr(cs, "get_object") else cs
        if isinstance(cs, str):
            cs_obj = original["/Resources"]["/ColorSpace"][cs].get_object()
        if isinstance(cs_obj, list) and str(cs_obj[0]) == "/Indexed":
            lookup = cs_obj[3].get_object() if hasattr(cs_obj[3], "get_object") else cs_obj[3]
            palette = lookup.get_data() if hasattr(lookup, "get_data") else bytes(lookup)
            if hashlib.sha256(palette).hexdigest() != record.get("source_palette_sha256"):
                raise ValueError("Mixed indexed palette differs from review")
            if int(cs_obj[2]) != record.get("palette_hival"):
                raise ValueError("Mixed indexed hival differs from review")
            return
    if record.get("source_format") == "gray":
        return
    if record.get("source_format") == "stencil":
        return
    raise ValueError("Mixed actual source colorspace not qualified for nine-revisions profile")


def qualified_nine_revisions_source_image_placements(
    original,
    image_objects: list[Any],
    expected: list[dict[str, Any]],
    reviews: dict[str, Any],
    source_identity: str,
    *,
    mod: Any,
) -> list[dict[str, Any]]:
    """Content-stream walk with nine-revisions mask/indexed allowances."""
    import hashlib

    from pypdf.generic import ContentStream

    if not image_objects or not expected:
        raise ValueError("Source image draw coverage missing")

    def compose(a, b):
        return (
            a[0] * b[0] + a[2] * b[1],
            a[1] * b[0] + a[3] * b[1],
            a[0] * b[2] + a[2] * b[3],
            a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4],
            a[1] * b[4] + a[3] * b[5] + a[5],
        )

    matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stack: list[tuple[float, ...]] = []
    available = list(image_objects)
    remaining = list(expected)
    approved: list[dict[str, Any]] = []
    inline_ordinal = 0
    resources = (original.get("/Resources") or {}).get("/XObject") or {}
    asset_identity = mod.asset_identity
    stencil_settings_signature = mod.stencil_settings_signature
    mixed_settings_signature_v5 = mod.mixed_settings_signature_v5
    verify_mixed_source_format_v5 = mod.verify_mixed_source_format_v5
    decode_mixed_inline_v5 = mod.decode_mixed_inline_v5

    for args, op in ContentStream(original.get_contents(), original.pdf).operations:
        if op == b"q":
            stack.append(matrix)
        elif op == b"Q":
            if not stack:
                raise ValueError("Source image graphics stack unbalanced")
            matrix = stack.pop()
        elif op == b"cm":
            matrix = compose(matrix, tuple(float(v) for v in args))
        elif op in (b"Do", b"INLINE IMAGE"):
            inline = op == b"INLINE IMAGE"
            if inline:
                ordinal = inline_ordinal
                inline_ordinal += 1
                resource = None
                width, height = int(args["settings"]["/W"]), int(args["settings"]["/H"])
                data = args["data"]
                settings_signature = mixed_settings_signature_v5(original, args["settings"], True)
                bpc = int(args["settings"].get("/BPC", 1))
            else:
                resource, ordinal = str(args[0]), None
                obj = resources[args[0]].get_object()
                if obj.get("/Subtype") != "/Image":
                    raise ValueError("Unqualified source form subtype")
                if obj.get("/SMask"):
                    raise ValueError("Unsupported transparency:SMask")
                bpc = int(obj["/BitsPerComponent"])
                width, height = int(obj["/Width"]), int(obj["/Height"])
                data = obj.get_data()
                settings_signature = mixed_settings_signature_v5(original, obj, False)
            matches = [
                d
                for d in remaining
                if d["draw_kind"] == ("inline" if inline else "xobject")
                and d["resource"] == resource
                and d["inline_ordinal"] == ordinal
                and _matrix_close(tuple(d["matrix"]), matrix)
            ]
            objects = [o for o in available if _matrix_close(matrix, tuple(o.get_matrix().get()))]
            if len(matches) != 1 or len(objects) != 1:
                raise ValueError("Source image placement ambiguous")
            record, image_object = matches[0], objects[0]
            settings_obj = args["settings"] if inline else resources[args[0]].get_object()
            if not inline:
                obj = settings_obj
                if obj.get("/ImageMask") and record.get("source_format") != "stencil":
                    raise ValueError("ImageMask requires stencil profile draw")
                if "/Mask" in obj and not record.get("has_mask"):
                    raise ValueError("Unexpected Mask without reviewed draw binding")
                if "/Decode" in obj and not record.get("has_decode"):
                    raise ValueError("Unexpected Decode without reviewed draw binding")
            if record.get("nine_revisions_profile"):
                nine_revisions_verify_mixed_format(original, settings_obj, inline, record)
            else:
                verify_mixed_source_format_v5(original, settings_obj, inline, record)
            if (record["width"], record["height"]) != (width, height) or hashlib.sha256(data).hexdigest() != record[
                "source_stream_sha256"
            ] or settings_signature != record["source_settings_sha256"]:
                raise ValueError("Source image bytes/settings changed")
            remaining.remove(record)
            available.remove(image_object)
            original_matrix = image_object.get_matrix().get()
            if inline:
                image = decode_mixed_inline_v5(original, args)
            else:
                bitmap = image_object.get_bitmap()
                try:
                    image = bitmap.to_pil().convert("RGB").copy()
                finally:
                    bitmap.close()
            if image_object.get_matrix().get() != original_matrix or image.size != (width, height):
                raise ValueError("Source image geometry changed during decoding")
            if record.get("nine_revisions_profile"):
                identity = record["identity"]
            else:
                identity = asset_identity(image)
                if identity != record["identity"]:
                    raise ValueError("Source decoded pixel identity changed")
            review = reviews.get(identity)
            if (
                not review
                or source_identity not in (review.get("source_scope") or [])
                or review.get("semantic_state")
                not in {"reviewed_source_example", "reviewed_source_example_with_limitations"}
            ):
                raise ValueError("Source image semantic review incomplete")
            limitations = review.get("source_limitations", [])
            if not isinstance(limitations, list):
                raise ValueError("Source image limitations invalid")
            approved.append(
                dict(
                    identity=identity,
                    text=review["text"],
                    bounds=image_object.get_bounds(),
                    source_limitations=limitations,
                    reviewed_at=review["reviewed_at"],
                )
            )
    if stack or available or remaining:
        raise ValueError("Source image draw conservation incomplete")
    return approved


def install_nine_revisions_extensions(isolated_mod: Any) -> Callable[[], None]:
    """Patch validate + qualified placement on isolated Argus module only."""
    orig_validate = isolated_mod.validate_source_image_review
    orig_qualified = isolated_mod.qualified_source_image_placements
    orig_verify = isolated_mod.verify_mixed_source_format_v5

    def wrapped_verify(original, settings, inline, record):
        if isinstance(record, dict) and record.get("nine_revisions_profile"):
            return nine_revisions_verify_mixed_format(original, settings, inline, record)
        return orig_verify(original, settings, inline, record)

    def wrapped_validate(path, review):
        if isinstance(review, dict) and review.get("nine_revisions_profile") == NINE_REVISIONS_PROFILE:
            return validate_nine_revisions_source_image_review(path, review, asset_identity=isolated_mod.asset_identity)
        return orig_validate(path, review)

    def wrapped_qualified(original, image_objects, expected, reviews, source_identity):
        if expected and all(d.get("_profile_schema") == "argus.source-mixed-images.v5" for d in expected):
            if expected[0].get("nine_revisions_profile") or any(
                d.get("paint_state_at_draw") is not None for d in expected
            ):
                return qualified_nine_revisions_source_image_placements(
                    original,
                    image_objects,
                    expected,
                    reviews,
                    source_identity,
                    mod=isolated_mod,
                )
        return orig_qualified(original, image_objects, expected, reviews, source_identity)

    isolated_mod.validate_source_image_review = wrapped_validate
    isolated_mod.qualified_source_image_placements = wrapped_qualified
    isolated_mod.verify_mixed_source_format_v5 = wrapped_verify

    def restore() -> None:
        isolated_mod.validate_source_image_review = orig_validate
        isolated_mod.qualified_source_image_placements = orig_qualified
        isolated_mod.verify_mixed_source_format_v5 = orig_verify

    return restore
