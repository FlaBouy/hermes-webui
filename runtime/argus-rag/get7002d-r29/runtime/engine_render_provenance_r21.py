"""Independence = separate executable, inputs, and output paths — not PNG SHA inequality."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


def poppler_pdftoppm_record(pdf_path: str, page_num: int, dest: Path, dpi: float) -> dict:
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
        str(dest.with_suffix("")),
    ]
    return {
        "engine": "poppler_pdftoppm",
        "command": cmd,
        "input_pdf": pdf_path,
        "output_path": str(dest.resolve()),
        "dpi": dpi,
    }


def pdfium_page_render_record(pdf_path: str, page_num: int, dest: Path, dpi: float) -> dict:
    scale = dpi / 72.0
    return {
        "engine": "pypdfium2_page_render",
        "command_summary": f"pypdfium2 PdfDocument.render page={page_num} scale={scale}",
        "input_pdf": pdf_path,
        "output_path": str(dest.resolve()),
        "dpi": dpi,
        "scale": scale,
    }


def pdfimages_page_record(pdf_path: str, page_num: int, image_root: Path) -> dict:
    cmd = [
        "pdfimages",
        "-png",
        "-f",
        str(page_num),
        "-l",
        str(page_num),
        "-p",
        pdf_path,
        str(image_root / f"p{page_num}"),
    ]
    return {"engine": "poppler_pdfimages", "command": cmd, "input_pdf": pdf_path, "image_root": str(image_root)}


def reject_provenance_fraud(
    left_path: Path,
    right_path: Path,
    left_prov: dict,
    right_prov: dict,
) -> str | None:
    """Reject self-copied or same-path evidence; allow equal SHA256 from independent engines."""
    lp = left_path.resolve()
    rp = right_path.resolve()
    if lp == rp:
        return "same_output_path"
    try:
        if lp.is_file() and rp.is_file() and os.path.samefile(lp, rp):
            return "same_inode_hardlink"
    except OSError:
        pass
    le = left_prov.get("engine", "")
    re = right_prov.get("engine", "")
    if le == re and le != "":
        return "duplicate_engine_label_without_distinct_executable"
    if le == "poppler_pdftoppm" and "pdftoppm" not in " ".join(left_prov.get("command") or []):
        return "poppler_provenance_missing_pdftoppm"
    return None


def run_pdfimages_page(pdf_path: str, page_num: int, image_root: Path) -> list[Path]:
    image_root.mkdir(parents=True, exist_ok=True)
    rec = pdfimages_page_record(pdf_path, page_num, image_root)
    subprocess.run(rec["command"], check=True, capture_output=True)
    return sorted(image_root.glob(f"p{page_num}-*.png"))
