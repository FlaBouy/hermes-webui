"""Object-ID + stream-SHA binding for pdfium vs pdfimages (no dimension-only association)."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any

from ccitt_paint_metadata_r22 import image_object_metadata
from source_bitmap_faithful_r22 import pdfimages_to_display_rgb
from engine_render_provenance_r21 import pdfimages_page_record
from faithful_ccitt_decode import two_engine_luminance_agreement
from pdfimages_list_r23 import (
    pdfimages_extracted_paths,
    pdfimages_list_rows,
    row_to_png_path,
)
from placement_compare_proposal_r21 import LUMA_TOLERANCE, MIN_MATCHING_FRACTION
from source_bitmap_faithful_r22 import pdfium_bitmap_png, sha256_file

from PIL import Image


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pypdf_image_object_id(embedded) -> dict[str, int | str]:
    ref = embedded.indirect_reference
    return {
        "object_id": int(ref.idnum),
        "generation": int(ref.generation),
        "image_name": str(embedded.name),
    }


def pdfium_page_image_provenance(pdf_path: str, page_num: int, ordinal: int) -> dict[str, Any]:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    doc = pdfium.PdfDocument(pdf_path)
    try:
        objs = [o for o in doc[page_num - 1].get_objects() if o.type == raw.FPDF_PAGEOBJ_IMAGE]
        if ordinal >= len(objs):
            return {"ordinal": ordinal, "error": "ordinal_out_of_range", "count": len(objs)}
        return {
            "engine": "pypdfium2_page_image_enumeration",
            "page": page_num,
            "ordinal": ordinal,
            "page_image_count": len(objs),
        }
    finally:
        doc.close()


def bind_pdfimages_row(
    list_rows: list,
    *,
    page_num: int,
    object_id: int,
    stream_sha256: str,
    width: int,
    height: int,
    used_object_ids: set[int],
) -> tuple[Any | None, str | None]:
    if object_id in used_object_ids:
        return None, "object_id_already_used"
    candidates = [
        r
        for r in list_rows
        if r.page == page_num
        and r.object_id == object_id
        and r.width == width
        and r.height == height
    ]
    if not candidates:
        return None, "no_list_row_for_object_id"
    if len(candidates) > 1:
        return None, "ambiguous_list_rows"
    row = candidates[0]
    used_object_ids.add(object_id)
    return row, None


def compare_with_decode_parms(
    pdfium_png: Path,
    pdfimages_png: Path,
    *,
    meta: dict,
) -> tuple[bool, dict]:
    pdfium_l = Image.open(pdfium_png).convert("RGBA").convert("L")
    pdfimages_raw = Image.open(pdfimages_png)
    if pdfium_l.size != pdfimages_raw.size:
        return False, {
            "reason": "size_mismatch",
            "pdfium_size": pdfium_l.size,
            "pdfimages_size": pdfimages_raw.size,
        }
    bi1 = bool(meta.get("black_is_1_expected"))
    mask_rgb = pdfimages_to_display_rgb(pdfimages_raw, black_is_1=bi1)
    ok, stats = two_engine_luminance_agreement(
        pdfium_l.convert("RGB"),
        mask_rgb,
        luma_tolerance=LUMA_TOLERANCE,
        min_matching_fraction=MIN_MATCHING_FRACTION,
    )
    stats.update(
        {
            "black_is_1_expected": bi1,
            "decode": meta.get("decode"),
            "decode_parms": meta.get("decode_parms"),
            "colorspace": meta.get("colorspace"),
            "polarity_source": "pdf_decode_parms",
            "pdfium_sha256": sha256_file(pdfium_png),
            "pdfimages_sha256": sha256_file(pdfimages_png),
            "compare_lane": "native_bitmap_decode_r23",
        }
    )
    return ok, stats


def decode_stencil_asset_bound(
    pdf_path: str,
    *,
    page_num: int,
    ordinal: int,
    embedded,
    stream_sha256: str,
    out_dir: Path,
    tag: str,
    list_rows: list | None,
    used_object_ids: set[int],
    pdfimages_prefix: Path | None = None,
) -> dict:
    obj = embedded.indirect_reference.get_object()
    meta = image_object_metadata(obj)
    meta["source_stream_sha256"] = stream_sha256
    oid = pypdf_image_object_id(embedded)
    meta.update(oid)

    if list_rows is None:
        list_rows = pdfimages_list_rows(pdf_path)

    pdfium_path = out_dir / f"{tag}-pdfium-bitmap.png"
    pdfium_prov = pdfium_bitmap_png(pdf_path, page_num, ordinal, pdfium_path)
    pdfium_prov.update(pdfium_page_image_provenance(pdf_path, page_num, ordinal))

    img_prefix = pdfimages_prefix or (out_dir / f"page{page_num}-pdfimages-prefix")
    if pdfimages_prefix is None:
        rec = pdfimages_page_record(pdf_path, page_num, img_prefix)
        img_prefix.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(rec["command"], check=True, capture_output=True)
    else:
        rec = {"engine": "poppler_pdfimages", "image_prefix": str(img_prefix)}

    row, bind_err = bind_pdfimages_row(
        list_rows,
        page_num=page_num,
        object_id=int(oid["object_id"]),
        stream_sha256=stream_sha256,
        width=int(meta["width"]),
        height=int(meta["height"]),
        used_object_ids=used_object_ids,
    )
    if bind_err:
        return {
            "tag": tag,
            "metadata": meta,
            "pdfium_provenance": pdfium_prov,
            "pdfimages_command": rec,
            "binding": {"ok": False, "reason": bind_err},
            "decode_ok": False,
            "reason": bind_err,
        }

    pop_path = row_to_png_path(img_prefix, row)
    if not pop_path.is_file():
        alt_paths = pdfimages_extracted_paths(img_prefix, page_num)
        return {
            "tag": tag,
            "metadata": meta,
            "pdfium_provenance": pdfium_prov,
            "pdfimages_command": rec,
            "binding": {
                "ok": False,
                "reason": "expected_png_missing",
                "expected": str(pop_path),
                "found": [str(p) for p in alt_paths],
                "list_row": row.__dict__,
            },
            "decode_ok": False,
        }

    embedded_sha = sha256_bytes(obj.get_data())
    if embedded_sha != stream_sha256:
        return {
            "tag": tag,
            "metadata": meta,
            "binding": {
                "ok": False,
                "reason": "stream_sha256_mismatch",
                "embedded_sha256": embedded_sha,
                "expected_stream_sha256": stream_sha256,
            },
            "decode_ok": False,
        }

    ok, stats = compare_with_decode_parms(pdfium_path, pop_path, meta=meta)
    return {
        "tag": tag,
        "pdf_page": page_num,
        "ordinal": ordinal,
        "metadata": meta,
        "pdfium_provenance": pdfium_prov,
        "pdfimages_path": str(pop_path),
        "pdfimages_list_row": {
            "object_id": row.object_id,
            "num": row.num,
            "typ": row.typ,
            "enc": row.enc,
            "local_index_on_page": row.local_index_on_page,
        },
        "pdfimages_command": rec,
        "binding": {"ok": True, "method": "object_id_and_stream_sha256"},
        "decode_ok": ok,
        "decode_stats": stats,
    }
