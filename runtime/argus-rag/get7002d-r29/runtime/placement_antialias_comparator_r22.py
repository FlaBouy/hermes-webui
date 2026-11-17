"""Evidence-based placement compare: ink geometry + edge band + shift search (proposal, not owner contract)."""
from __future__ import annotations

from dataclasses import dataclass

from PIL import Image, ImageChops, ImageFilter


PROPOSAL_ID = "cursor-rag-pdf-placement-antialias-ink-r22"
# Calibrated on GET-7002D mutation suite; Root review required before any promotion.
PROPOSED_MAX_SHIFT_PX = 2
PROPOSED_MIN_INK_JACCARD = 0.92
PROPOSED_MIN_EDGE_RECALL = 0.88


@dataclass
class PlacementCompareResult:
    agree_proposed: bool
    best_shift: tuple[int, int]
    ink_jaccard: float
    edge_recall: float
    size_mismatch: bool
    details: dict


def _to_luma(img: Image.Image) -> Image.Image:
    return img.convert("RGB").convert("L")


def _ink_mask(luma: Image.Image, *, paper_threshold: int = 248) -> Image.Image:
    return luma.point(lambda p: 255 if p < paper_threshold else 0, mode="L")


def _shift(img: Image.Image, dx: int, dy: int, fill: int = 0) -> Image.Image:
    if dx == 0 and dy == 0:
        return img
    out = Image.new("L", img.size, fill)
    out.paste(img, (dx, dy))
    return out


def _jaccard(a: Image.Image, b: Image.Image) -> float:
    pa, pb = a.load(), b.load()
    w, h = a.size
    inter = union = 0
    for y in range(h):
        for x in range(w):
            va, vb = pa[x, y], pb[x, y]
            ia, ib = va > 0, vb > 0
            if ia or ib:
                union += 1
                if ia and ib:
                    inter += 1
    return inter / union if union else 1.0


def _edge_recall(ink_a: Image.Image, ink_b: Image.Image) -> float:
    edge_a = ink_a.filter(ImageFilter.MaxFilter(3))
    edge_b = ink_b.filter(ImageFilter.MaxFilter(3))
    pa, pb = edge_a.load(), edge_b.load()
    w, h = edge_a.size
    need = hit = 0
    for y in range(h):
        for x in range(w):
            if pa[x, y] > 0:
                need += 1
                if pb[x, y] > 0:
                    hit += 1
    return hit / need if need else 1.0


def compare_placement(
    pdfium_crop: Image.Image,
    poppler_crop: Image.Image,
    *,
    max_shift: int = PROPOSED_MAX_SHIFT_PX,
    min_ink_jaccard: float = PROPOSED_MIN_INK_JACCARD,
    min_edge_recall: float = PROPOSED_MIN_EDGE_RECALL,
) -> PlacementCompareResult:
    a, b = _to_luma(pdfium_crop), _to_luma(poppler_crop)
    if a.size != b.size:
        w, h = max(a.width, b.width), max(a.height, b.height)
        ca, cb = Image.new("L", (w, h), 255), Image.new("L", (w, h), 255)
        ca.paste(a, (0, 0))
        cb.paste(b, (0, 0))
        a, b = ca, cb
        size_note = {"pdfium": pdfium_crop.size, "poppler": poppler_crop.size, "padded_to": (w, h)}
    else:
        size_note = None
    ink_a, ink_b = _ink_mask(a), _ink_mask(b)
    best = {"shift": (0, 0), "jaccard": -1.0, "edge": 0.0}
    for dy in range(-max_shift, max_shift + 1):
        for dx in range(-max_shift, max_shift + 1):
            sb = _shift(ink_b, dx, dy)
            j = _jaccard(ink_a, sb)
            e = _edge_recall(ink_a, sb)
            if j > best["jaccard"] or (j == best["jaccard"] and e > best["edge"]):
                best = {"shift": (dx, dy), "jaccard": j, "edge": e}
    agree = best["jaccard"] >= min_ink_jaccard and best["edge"] >= min_edge_recall
    return PlacementCompareResult(
        agree_proposed=agree,
        best_shift=tuple(best["shift"]),
        ink_jaccard=round(best["jaccard"], 6),
        edge_recall=round(best["edge"], 6),
        size_mismatch=size_note is not None,
        details={
            "proposal_id": PROPOSAL_ID,
            "proposed_thresholds": {
                "max_shift_px": max_shift,
                "min_ink_jaccard": min_ink_jaccard,
                "min_edge_recall": min_edge_recall,
            },
            "size_note": size_note,
            "not_owner_contract": True,
            "legacy_luma985_note": "Supersedes R20 0.985 luma-only gate for placement evidence; Root must approve proposal.",
        },
    )


def mutate_blank(img: Image.Image) -> Image.Image:
    return Image.new("RGB", img.size, (255, 255, 255))


def mutate_invert(img: Image.Image) -> Image.Image:
    return ImageChops.invert(img.convert("RGB"))


def mutate_shift(img: Image.Image, dx: int, dy: int) -> Image.Image:
    out = Image.new("RGB", img.size, (255, 255, 255))
    out.paste(img.convert("RGB"), (dx, dy))
    return out
