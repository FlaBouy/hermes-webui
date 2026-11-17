"""Parse poppler pdfimages -list for object-ID-backed binding."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PdfImagesListRow:
    page: int
    num: int
    typ: str
    width: int
    height: int
    color: str
    comp: int
    bpc: int
    enc: str
    object_id: int
    local_index_on_page: int


_HEADER = re.compile(r"^page\s+num\s+type", re.I)


def pdfimages_list_rows(pdf_path: str) -> list[PdfImagesListRow]:
    proc = subprocess.run(
        ["pdfimages", "-list", pdf_path],
        check=True,
        capture_output=True,
        text=True,
    )
    lines = proc.stdout.splitlines()
    rows: list[PdfImagesListRow] = []
    per_page_count: dict[int, int] = {}
    for line in lines:
        if not line.strip() or line.startswith("-") or _HEADER.search(line):
            continue
        parts = line.split()
        if len(parts) < 13:
            continue
        page = int(parts[0])
        num = int(parts[1])
        typ = parts[2]
        width = int(parts[3])
        height = int(parts[4])
        color = parts[5]
        comp = int(parts[6])
        bpc = int(parts[7])
        enc = parts[8]
        object_id = int(parts[10])
        local = per_page_count.get(page, 0)
        per_page_count[page] = local + 1
        rows.append(
            PdfImagesListRow(
                page=page,
                num=num,
                typ=typ,
                width=width,
                height=height,
                color=color,
                comp=comp,
                bpc=bpc,
                enc=enc,
                object_id=object_id,
                local_index_on_page=local,
            )
        )
    return rows


def pdfimages_extracted_paths(image_prefix: Path, page_num: int) -> list[Path]:
    """Files from `pdfimages -png -p ... {prefix}` live beside prefix: prefix-PPP-NNN.png."""
    pattern = f"{image_prefix.name}-{page_num:03d}-*.png"
    return sorted(image_prefix.parent.glob(pattern))


def row_to_png_path(image_prefix: Path, row: PdfImagesListRow) -> Path:
    return image_prefix.parent / f"{image_prefix.name}-{row.page:03d}-{row.local_index_on_page:03d}.png"
