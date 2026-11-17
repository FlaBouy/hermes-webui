"""Native-resolution source bitmap via pdfimages vs pdfium get_bitmap (decode lane, not full-page placement)."""
from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image

from faithful_ccitt_decode import two_engine_luminance_agreement
from placement_compare_proposal_r21 import LUMA_TOLERANCE, MIN_MATCHING_FRACTION


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def pdfium_image_bitmap(pdf_path: str, page_num: int, image_ordinal: int, dest: Path) -> dict:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    dest.parent.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(pdf_path)
    try:
        objs = [o for o in doc[page_num - 1].get_objects() if o.type == raw.FPDF_PAGEOBJ_IMAGE]
        bmp = objs[image_ordinal].get_bitmap()
        try:
            pil = bmp.to_pil().convert("RGBA")
            pil.save(dest)
            return {"size": pil.size, "mode": pil.mode, "ordinal": image_ordinal}
        finally:
            bmp.close()
    finally:
        doc.close()


def pdfium_rgba_to_compare_luma(src: Image.Image) -> Image.Image:
    """Pdfium get_bitmap is paint-context RGBA; compare on luma, not raw 1-bit mask."""
    rgba = src.convert("RGBA")
    return rgba.convert("L")


def ccitt_1bit_to_display_rgb(src: Image.Image, *, black_is_1: bool = True) -> Image.Image:
    """Map 1-bit mask to RGB for compare — white paper background, black ink."""
    g = src.convert("L")
    px = g.load()
    w, h = g.size
    out = Image.new("RGB", (w, h), (255, 255, 255))
    op = out.load()
    for y in range(h):
        for x in range(w):
            v = px[x, y]
            ink = v < 128 if black_is_1 else v >= 128
            if ink:
                op[x, y] = (0, 0, 0)
    return out


def compare_bitmap_decode(
    pdfium_png: Path,
    pdfimages_png: Path,
    *,
    black_is_1: bool = True,
) -> tuple[bool, dict]:
    pdfium_l = pdfium_rgba_to_compare_luma(Image.open(pdfium_png))
    pdfimages_1 = Image.open(pdfimages_png)
    if pdfium_l.size != pdfimages_1.size:
        return False, {
            "reason": "size_mismatch",
            "pdfium_size": pdfium_l.size,
            "pdfimages_size": pdfimages_1.size,
            "pdfium_sha256": sha256_file(pdfium_png),
            "pdfimages_sha256": sha256_file(pdfimages_png),
        }
    polarity_stats = {}
    best_frac = 0.0
    best_ok = False
    best_key = None
    for key, bi1 in (("black_is_1_true", True), ("black_is_1_false", False)):
        mask_rgb = ccitt_1bit_to_display_rgb(pdfimages_1, black_is_1=bi1)
        ok, stats = two_engine_luminance_agreement(
            pdfium_l.convert("RGB"),
            mask_rgb,
            luma_tolerance=LUMA_TOLERANCE,
            min_matching_fraction=MIN_MATCHING_FRACTION,
        )
        polarity_stats[key] = stats["matching_fraction"]
        if stats["matching_fraction"] > best_frac:
            best_frac = stats["matching_fraction"]
            best_ok = ok
            best_key = key
    stats = {
        "matching_fraction": best_frac,
        "best_black_is_1_polarity": best_key,
        "polarity_matching_fractions": polarity_stats,
        "pixels": pdfium_l.width * pdfium_l.height,
        "luma_tolerance": LUMA_TOLERANCE,
        "pdfium_sha256": sha256_file(pdfium_png),
        "pdfimages_sha256": sha256_file(pdfimages_png),
        "bytes_equal": sha256_file(pdfium_png) == sha256_file(pdfimages_png),
        "compare_lane": "native_resolution_bitmap_decode_not_fullpage_placement",
        "pdfium_representation": "pypdfium2_get_bitmap_RGBA_paint_context",
        "pdfimages_representation": "poppler_pdfimages_native_CCITT_PNG",
        "note": "Polarity reported explicitly; no invert-until-pass waiver.",
    }
    return best_ok, stats
