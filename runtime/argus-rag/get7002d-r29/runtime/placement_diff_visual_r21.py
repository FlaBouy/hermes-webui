"""Side-by-side and difference heatmap for two-engine placement crops."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance


def luma_diff_heatmap(a: Image.Image, b: Image.Image) -> Image.Image:
    a = a.convert("RGB")
    b = b.convert("RGB")
    if a.size != b.size:
        w, h = max(a.width, b.width), max(a.height, b.height)
        ca, cb = Image.new("RGB", (w, h), (255, 255, 255)), Image.new("RGB", (w, h), (255, 255, 255))
        ca.paste(a, (0, 0))
        cb.paste(b, (0, 0))
        a, b = ca, cb
    diff = ImageChops.difference(a, b).convert("L")
    return ImageEnhance.Contrast(diff).enhance(4.0).convert("RGB")


def side_by_side(a: Image.Image, b: Image.Image, heat: Image.Image) -> Image.Image:
    a, b, heat = a.convert("RGB"), b.convert("RGB"), heat.convert("RGB")
    w = max(a.width, b.width, heat.width)
    h = max(a.height, b.height, heat.height)

    def pad(im: Image.Image) -> Image.Image:
        c = Image.new("RGB", (w, h), (255, 255, 255))
        c.paste(im, (0, 0))
        return c

    row1 = Image.new("RGB", (w * 2, h), (255, 255, 255))
    row1.paste(pad(a), (0, 0))
    row1.paste(pad(b), (w, 0))
    row2 = pad(heat)
    out = Image.new("RGB", (w * 2, h * 2), (240, 240, 240))
    out.paste(row1, (0, 0))
    out.paste(row2, (0, h))
    return out


def write_placement_diagnostic(
    pdfium_crop: Image.Image,
    poppler_crop: Image.Image,
    dest_dir: Path,
    stem: str,
) -> dict:
    dest_dir.mkdir(parents=True, exist_ok=True)
    heat = luma_diff_heatmap(pdfium_crop, poppler_crop)
    panel = side_by_side(pdfium_crop, poppler_crop, heat)
    p_pdf = dest_dir / f"{stem}-pdfium-crop.png"
    p_pop = dest_dir / f"{stem}-poppler-crop.png"
    p_heat = dest_dir / f"{stem}-diff-heatmap.png"
    p_panel = dest_dir / f"{stem}-side-by-side.png"
    pdfium_crop.save(p_pdf)
    poppler_crop.save(p_pop)
    heat.save(p_heat)
    panel.save(p_panel)
    return {
        "pdfium_crop": str(p_pdf),
        "poppler_crop": str(p_pop),
        "heatmap": str(p_heat),
        "panel": str(p_panel),
    }
