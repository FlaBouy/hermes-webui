"""Two-engine page placement crops: matched DPI Poppler + pdfium; conservative luma proposal (not Oct31 owner contract)."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from faithful_ccitt_decode import crop_fullpage_to_user_rect, user_space_image_rect
from oct31_source_fidelity_contract import (
    LUMA_TOLERANCE,
    MAX_SUBPIXEL_ALIGNMENT_SHIFT,
    MIN_MATCHING_FRACTION,
    REFERENCE,
)
from faithful_ccitt_decode import two_engine_luminance_agreement


def render_dpi_from_reference(full_height_px: int, page_height_pt: float) -> float:
    return full_height_px / page_height_pt * 72.0


def render_poppler_page_png(pdf_path: str, page_num: int, dest: Path, dpi: float) -> None:
    """Independent Poppler render (pdftoppm); never copy pdfium output."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        prefix = Path(td) / "page"
        cmd = [
            "pdftoppm",
            "-png",
            "-singlefile",
            "-r",
            str(round(dpi, 4)),
            "-f",
            str(page_num),
            "-l",
            str(page_num),
            pdf_path,
            str(prefix),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        out = prefix.with_suffix(".png")
        if not out.is_file():
            raise FileNotFoundError(f"pdftoppm did not produce {out}")
        dest.write_bytes(out.read_bytes())


def render_pdfium_page_png(pdf_path: str, page_num: int, dest: Path, dpi: float) -> None:
    import pypdfium2 as pdfium

    scale = dpi / 72.0
    doc = pdfium.PdfDocument(pdf_path)
    try:
        bmp = doc[page_num - 1].render(scale=scale)
        try:
            bmp.to_pil().convert("RGB").save(dest)
        finally:
            bmp.close()
    finally:
        doc.close()


def _shift_crop(img: Image.Image, dx: int, dy: int) -> Image.Image:
    if dx == 0 and dy == 0:
        return img
    w, h = img.size
    out = Image.new("RGB", (w, h), (255, 255, 255))
    out.paste(img, (dx, dy))
    return out


def placement_agreement(
    pdfium_crop: Image.Image,
    poppler_crop: Image.Image,
    *,
    max_shift: int = MAX_SUBPIXEL_ALIGNMENT_SHIFT,
) -> tuple[bool, dict]:
    """Subpixel alignment search then conservative luma agreement (see placement-threshold-provenance-r21.json)."""
    if pdfium_crop.size != poppler_crop.size:
        # pad to common max
        w = max(pdfium_crop.width, poppler_crop.width)
        h = max(pdfium_crop.height, poppler_crop.height)
        c1 = Image.new("RGB", (w, h), (255, 255, 255))
        c2 = Image.new("RGB", (w, h), (255, 255, 255))
        c1.paste(pdfium_crop.convert("RGB"), (0, 0))
        c2.paste(poppler_crop.convert("RGB"), (0, 0))
        pdfium_crop, poppler_crop = c1, c2
    best = {"matching_fraction": 0.0, "shift": (0, 0)}
    for dy in range(-max_shift, max_shift + 1):
        for dx in range(-max_shift, max_shift + 1):
            ok, stats = two_engine_luminance_agreement(
                _shift_crop(pdfium_crop, dx, dy),
                poppler_crop,
                luma_tolerance=LUMA_TOLERANCE,
                min_matching_fraction=MIN_MATCHING_FRACTION,
            )
            if stats["matching_fraction"] > best["matching_fraction"]:
                best = {**stats, "shift": (dx, dy), "agree": ok}
    ok = bool(best.get("agree"))
    return ok, {
        "reference": REFERENCE,
        "best_shift": best.get("shift"),
        "matching_fraction": best.get("matching_fraction"),
        "luma_tolerance": LUMA_TOLERANCE,
        "min_required": MIN_MATCHING_FRACTION,
    }


def crops_for_draw(
    pdf_path: str,
    page_num: int,
    matrix: list[float],
    page_width_pt: float,
    page_height_pt: float,
    pdfium_full: Image.Image,
    poppler_full: Image.Image,
) -> tuple[Image.Image, Image.Image]:
    rect = user_space_image_rect(matrix)
    c1 = crop_fullpage_to_user_rect(pdfium_full, page_height_pt, rect, page_width_pt=page_width_pt)
    c2 = crop_fullpage_to_user_rect(poppler_full, page_height_pt, rect, page_width_pt=page_width_pt)
    return c1, c2
