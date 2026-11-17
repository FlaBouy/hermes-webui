"""Crop Poppler top-left word boxes from matched-DPI full-page renders."""
from __future__ import annotations

from PIL import Image


def crop_word_region(
    full: Image.Image,
    *,
    page_width_pt: float,
    page_height_pt: float,
    bbox: dict,
    margin_px: int = 4,
) -> tuple[Image.Image | None, dict]:
    """bbox uses Poppler xMin/xMax/yMin/yMax top-left origin."""
    sx = full.width / page_width_pt
    sy = full.height / page_height_pt
    x0 = int(float(bbox["xMin"]) * sx) - margin_px
    x1 = int(float(bbox["xMax"]) * sx) + margin_px
    y0 = int(float(bbox["yMin"]) * sy) - margin_px
    y1 = int(float(bbox["yMax"]) * sy) + margin_px
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(full.width, x1), min(full.height, y1)
    meta = {
        "crop_px": [x0, y0, x1, y1],
        "scale_xy": [sx, sy],
        "page_size_pt": [page_width_pt, page_height_pt],
        "full_render_px": [full.width, full.height],
        "coord_origin": "POPPLER_TOPLEFT_ON_FULLPAGE_RENDER",
    }
    if x1 <= x0 or y1 <= y0:
        meta["reject"] = "degenerate_or_oob"
        return None, meta
    crop = full.crop((x0, y0, x1, y1))
    extrema = crop.convert("L").getextrema()
    if extrema[0] == extrema[1] == 255:
        meta["reject"] = "blank_crop"
        return None, meta
    return crop, meta
