"""Page boxes and Poppler display ↔ render pixel mapping (rotation-aware)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PageRenderGeometry:
    """PDFium page.get_size() matches Poppler display space when crop origin is zero."""

    rotation: int
    page_width_pt: float
    page_height_pt: float
    cropbox: tuple[float, float, float, float]
    mediabox: tuple[float, float, float, float]

    @property
    def display_width_pt(self) -> float:
        return self.page_width_pt

    @property
    def display_height_pt(self) -> float:
        return self.page_height_pt

    def assert_zero_crop_origin(self) -> None:
        if abs(self.cropbox[0]) + abs(self.cropbox[1]) > 0.01:
            raise ValueError("Nonzero crop origin requires geometry qualification")


def word_bounds_pdfium(page_rotation: int, page_w: float, page_h: float, attrib: dict[str, Any]) -> tuple[float, float, float, float]:
    """Poppler top-left word attrib → PDFium l,b,r,t (matches Argus word_bounds)."""
    x1, x2, y1, y2 = (float(attrib["xMin"]), float(attrib["xMax"]), float(attrib["yMin"]), float(attrib["yMax"]))
    rot = int(page_rotation) % 360
    w, h = page_w, page_h
    if rot == 90:
        return y1, x1, y2, x2
    if rot == 180:
        return w - x2, y1, w - x1, y2
    if rot == 270:
        return h - y2, w - x2, h - y1, w - x1
    return x1, h - y2, x2, h - y1


def pdfium_bounds_to_display(
    l: float, b: float, r: float, t: float, *, rotation: int, page_w: float, page_h: float
) -> tuple[float, float, float, float]:
    """Inverse of Argus source_bounds_to_display (display top-left l,t,r,b)."""
    rot = int(rotation) % 360
    w, h = page_w, page_h
    if rot == 90:
        return b, l, t, r
    if rot == 180:
        return w - r, b, w - l, t
    if rot == 270:
        return w - t, h - r, w - b, h - l
    return l, h - t, r, h - b


def poppler_attrib_to_display_box(attrib: dict[str, Any]) -> tuple[float, float, float, float] | None:
    try:
        return (
            float(attrib["xMin"]),
            float(attrib["yMin"]),
            float(attrib["xMax"]),
            float(attrib["yMax"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def display_box_to_render_px(
    dl: float,
    dt: float,
    dr: float,
    db: float,
    geom: PageRenderGeometry,
    render_width_px: int,
    render_height_px: int,
    *,
    min_pad_px: int = 10,
) -> tuple[int, int, int, int] | None:
    if geom.display_width_pt <= 0 or geom.display_height_pt <= 0:
        return None
    sx = render_width_px / geom.display_width_pt
    sy = render_height_px / geom.display_height_pt
    left = dl * sx
    right = dr * sx
    upper = dt * sy
    lower = db * sy
    if right <= left:
        span_y = max(lower - upper, 1.0)
        half_w = max(span_y * 0.35, min_pad_px)
        cx = (left + right) / 2.0 if right > left else left
        left, right = cx - half_w, cx + half_w
    if lower <= upper:
        span_x = max(right - left, 1.0)
        half_h = max(span_x * 0.35, min_pad_px)
        cy = (upper + lower) / 2.0
        upper, lower = cy - half_h, cy + half_h
    pad = max(min_pad_px, int(min(render_width_px, render_height_px) * 0.002))
    left_i = max(0, int(math.floor(left)) - pad)
    upper_i = max(0, int(math.floor(upper)) - pad)
    right_i = min(render_width_px, int(math.ceil(right)) + pad)
    lower_i = min(render_height_px, int(math.ceil(lower)) + pad)
    if right_i - left_i < 4 or lower_i - upper_i < 4:
        return None
    return left_i, upper_i, right_i, lower_i


def poppler_bbox_to_render_px(
    bbox: dict[str, Any],
    geom: PageRenderGeometry,
    render_width_px: int,
    render_height_px: int,
) -> tuple[int, int, int, int] | None:
    box = poppler_attrib_to_display_box(bbox)
    if box is None:
        return None
    dl, dt, dr, db = box
    return display_box_to_render_px(dl, dt, dr, db, geom, render_width_px, render_height_px)


def load_geometry_from_pdfium_page(page: Any) -> PageRenderGeometry:
    w, h = page.get_size()
    crop = page.get_cropbox()
    mediabox = page.get_mediabox()
    return PageRenderGeometry(
        rotation=int(page.get_rotation() or 0) % 360,
        page_width_pt=float(w),
        page_height_pt=float(h),
        cropbox=tuple(float(x) for x in crop),
        mediabox=tuple(float(x) for x in mediabox),
    )


def render_scale_matches_geometry(geom: PageRenderGeometry, render_width_px: int, render_height_px: int, *, tol: float = 0.02) -> bool:
    sx = render_width_px / geom.display_width_pt
    sy = render_height_px / geom.display_height_pt
    return abs(sx - sy) / sx <= tol
