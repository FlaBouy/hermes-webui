"""Faithful native-resolution bitmap decode: metadata-fixed polarity, dual-engine provenance."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from PIL import Image

from ccitt_paint_metadata_r22 import image_object_metadata
from engine_render_provenance_r21 import pdfimages_page_record, pdfium_page_render_record
from faithful_ccitt_decode import two_engine_luminance_agreement
from placement_compare_proposal_r21 import LUMA_TOLERANCE, MIN_MATCHING_FRACTION


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def pdfium_bitmap_png(pdf_path: str, page_num: int, ordinal: int, dest: Path) -> dict:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    dest.parent.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(pdf_path)
    try:
        objs = [o for o in doc[page_num - 1].get_objects() if o.type == raw.FPDF_PAGEOBJ_IMAGE]
        bmp = objs[ordinal].get_bitmap()
        try:
            pil = bmp.to_pil().convert("RGBA")
            pil.save(dest)
        finally:
            bmp.close()
    finally:
        doc.close()
    prov = {
        "engine": "pypdfium2_get_bitmap",
        "page": page_num,
        "ordinal": ordinal,
        "output_sha256": sha256_file(dest),
    }
    return prov


def pdfimages_for_page(pdf_path: str, page_num: int, root: Path) -> tuple[list[Path], dict]:
    root.mkdir(parents=True, exist_ok=True)
    rec = pdfimages_page_record(pdf_path, page_num, root)
    subprocess.run(rec["command"], check=True, capture_output=True)
    paths = sorted(root.glob(f"p{page_num}-*.png"))
    return paths, rec


def pdfimages_to_display_rgb(src: Image.Image, *, black_is_1: bool) -> Image.Image:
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


def compare_native_bitmap(
    pdfium_png: Path,
    pdfimages_png: Path,
    *,
    black_is_1_expected: bool,
) -> tuple[bool, dict]:
    pdfium_l = Image.open(pdfium_png).convert("RGBA").convert("L")
    pdfimages_raw = Image.open(pdfimages_png)
    if pdfium_l.size != pdfimages_raw.size:
        return False, {
            "reason": "size_mismatch",
            "pdfium_size": pdfium_l.size,
            "pdfimages_size": pdfimages_raw.size,
        }
    mask_rgb = pdfimages_to_display_rgb(pdfimages_raw, black_is_1=black_is_1_expected)
    ok, stats = two_engine_luminance_agreement(
        pdfium_l.convert("RGB"),
        mask_rgb,
        luma_tolerance=LUMA_TOLERANCE,
        min_matching_fraction=MIN_MATCHING_FRACTION,
    )
    stats.update(
        {
            "black_is_1_expected": black_is_1_expected,
            "polarity_source": "pdf_decode_parms_not_best_of_two",
            "pdfium_sha256": sha256_file(pdfium_png),
            "pdfimages_sha256": sha256_file(pdfimages_png),
            "compare_lane": "native_bitmap_decode",
        }
    )
    return ok, stats


def match_pdfimages_to_stream(
    pdfimages_paths: list[Path],
    *,
    width: int,
    height: int,
    stream_sha256: str,
    used: set[str],
) -> Path | None:
    for p in pdfimages_paths:
        key = str(p.resolve())
        if key in used:
            continue
        with Image.open(p) as im:
            if im.size == (width, height):
                used.add(key)
                return p
    return None


def decode_stencil_asset(
    pdf_path: str,
    *,
    page_num: int,
    ordinal: int,
    obj,
    stream_sha256: str,
    out_dir: Path,
    tag: str,
) -> dict:
    meta = image_object_metadata(obj)
    meta["source_stream_sha256"] = stream_sha256
    pdfium_path = out_dir / f"{tag}-pdfium-bitmap.png"
    pdfium_prov = pdfium_bitmap_png(pdf_path, page_num, ordinal, pdfium_path)
    img_root = out_dir / f"{tag}-pdfimages"
    pdfimages_paths, pdfimages_cmd = pdfimages_for_page(pdf_path, page_num, img_root)
    pop_path = match_pdfimages_to_stream(
        pdfimages_paths,
        width=meta["width"],
        height=meta["height"],
        stream_sha256=stream_sha256,
        used=set(),
    )
    if not pop_path:
        return {
            "tag": tag,
            "metadata": meta,
            "pdfium_provenance": pdfium_prov,
            "pdfimages_command": pdfimages_cmd,
            "decode_ok": False,
            "reason": "no_pdfimages_size_match",
        }
    ok, stats = compare_native_bitmap(
        pdfium_path,
        pop_path,
        black_is_1_expected=meta["black_is_1_expected"],
    )
    return {
        "tag": tag,
        "pdf_page": page_num,
        "ordinal": ordinal,
        "metadata": meta,
        "pdfium_provenance": pdfium_prov,
        "pdfimages_path": str(pop_path),
        "pdfimages_command": pdfimages_cmd,
        "decode_ok": ok,
        "decode_stats": stats,
    }
