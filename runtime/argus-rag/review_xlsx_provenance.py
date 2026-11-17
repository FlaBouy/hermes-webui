"""Faithful XLSX sheet/cell provenance adapter (default-off cohort). Isolated candidate."""
from __future__ import annotations

import hashlib
import json
import os
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from review_readiness import NotReady

from xlsx_cell_inventory import inventory_digest, inventory_from_ooxml, canonical_cell_render_text

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
ERROR_BY_CODE = {
    "0": "#NULL!",
    "1": "#DIV/0!",
    "2": "#VALUE!",
    "3": "#REF!",
    "4": "#NAME?",
    "5": "#NUM!",
    "6": "#N/A",
    "7": "#GETTING_DATA",
}


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def selection(path: Path):
    root = os.environ.get("ARGUS_REVIEW_STATE_DIR")
    if not root:
        return None
    cfg_path = Path(root) / "xlsx-recovery-cohort.json"
    if not cfg_path.is_file():
        return None
    cfg = json.loads(cfg_path.read_text())
    if cfg.get("schema") != "argus.xlsx-recovery-cohort.v1":
        raise NotReady("XLSX recovery schema invalid")
    entry = cfg.get("sources", {}).get(str(Path(path).resolve()))
    if entry is None:
        return None
    if digest(path) != entry.get("source_hash"):
        raise NotReady("XLSX source/hash changed")
    return Path(root), entry


def _cell_record(sheet_title: str, coordinate: str, formula, cached, cached_error) -> dict | None:
    if formula is None and cached is None:
        return None
    parts = []
    if formula is not None:
        parts.append(f"formula={formula}")
    if cached is not None and cached != formula:
        parts.append(f"cached={cached}")
    if not parts and cached is not None:
        parts.append(f"value={cached}")
    text = " ".join(parts)
    if not str(text).strip():
        return None
    coord = f"{sheet_title}!{coordinate}"
    return {
        "source_format": "xlsx",
        "source_locator": coord,
        "text": text,
        "items": [
            {
                "text": text,
                "source_locator": coord,
                "label": "xlsx_cell",
                "content_layer": "source",
                "cell_formula": formula,
                "cell_cached_value": cached,
                "cached_error_literal": cached_error,
            }
        ],
        "processed": True,
        "quality_state": "verified",
    }


def _decode_cell_value(cell: ET.Element, shared: list[str]) -> tuple[object | None, str | None]:
    cell_type = cell.get("t")
    value_el = cell.find(f"{MAIN}v")
    inline = cell.find(f"{MAIN}is")
    raw = value_el.text if value_el is not None and value_el.text is not None else None
    if cell_type == "s" and raw is not None:
        try:
            return shared[int(raw)], None
        except (ValueError, IndexError):
            raise NotReady("XLSX shared string index invalid")
    if cell_type == "inlineStr" and inline is not None:
        t = inline.find(f".//{MAIN}t")
        return (t.text if t is not None else ""), None
    if cell_type == "e" and raw is not None:
        err = ERROR_BY_CODE.get(raw, f"#ERR{raw}")
        return err, err
    if cell_type == "str" and raw is not None:
        return raw, None
    if cell_type == "b" and raw is not None:
        return raw == "1", None
    if raw is not None:
        try:
            if "." in raw:
                return float(raw), None
            return int(raw), None
        except ValueError:
            return raw, None
    return None, None


def _block_from_inventory_cell(loc: str, cell: dict) -> dict:
    formula = cell.get("cell_formula")
    cached = cell.get("cell_cached_value")
    cached_error = cell.get("cached_error_literal")
    raw_v = cell.get("raw_v")
    cell_type = cell.get("cell_type")
    from review_readiness import usable

    text = usable(canonical_cell_render_text(cell))
    return {
        "source_format": "xlsx",
        "source_locator": loc,
        "text": text,
        "items": [
            {
                "text": text,
                "source_locator": loc,
                "label": "xlsx_cell",
                "content_layer": "source",
                "cell_formula": formula,
                "cell_cached_value": cached,
                "cached_error_literal": cached_error,
                "raw_v": raw_v,
                "cell_type": cell_type,
            }
        ],
        "processed": True,
        "quality_state": "verified",
    }


def _extract_ooxml(path: Path) -> tuple[list[dict], list[dict]]:
    cells = inventory_from_ooxml(path)
    blocks = [_block_from_inventory_cell(loc, cell) for loc, cell in sorted(cells.items())]
    sheet_meta: list[dict] = []
    by_sheet: dict[str, int] = {}
    for loc in cells:
        sheet = loc.split("!", 1)[0]
        by_sheet[sheet] = by_sheet.get(sheet, 0) + 1
    for sheet, count in sorted(by_sheet.items()):
        sheet_meta.append({"sheet": sheet, "indexed_cells": count})
    return blocks, sheet_meta


def _extract_openpyxl(path: Path) -> tuple[list[dict], list[dict]]:
    from openpyxl import load_workbook

    wb_formula = load_workbook(path, read_only=True, data_only=False)
    wb_cached = load_workbook(path, read_only=True, data_only=True)
    blocks: list[dict] = []
    sheet_meta: list[dict] = []
    try:
        for sheet_name in wb_formula.sheetnames:
            ws_f = wb_formula[sheet_name]
            ws_c = wb_cached[sheet_name]
            sheet_cells = 0
            for row_f, row_c in zip(ws_f.iter_rows(), ws_c.iter_rows()):
                for cell_f, cell_c in zip(row_f, row_c):
                    formula = cell_f.value if cell_f.data_type == "f" else None
                    cached = cell_c.value
                    cached_error = cached if isinstance(cached, str) and cached.startswith("#") else None
                    rec = _cell_record(sheet_name, cell_f.coordinate, formula, cached, cached_error)
                    if rec is None:
                        continue
                    blocks.append(rec)
                    sheet_cells += 1
            sheet_meta.append({"sheet": sheet_name, "indexed_cells": sheet_cells})
    finally:
        wb_formula.close()
        wb_cached.close()
    return blocks, sheet_meta


def extract_selected(path: Path, state=lambda _v: None):
    chosen = selection(path)
    if chosen is None:
        raise NotReady("XLSX recovery requires exact source/hash selection")
    _root, entry = chosen
    expected = entry["source_hash"]
    state("INGESTING")
    blocks, sheet_meta = _extract_ooxml(path)
    engine = "ooxml_zip_source_cells_v1"
    if not blocks:
        raise NotReady("XLSX has no indexable cell content", "FAILED")
    if digest(path) != expected:
        raise NotReady("XLSX source changed during recovery")
    ooxml_cells = inventory_from_ooxml(path)
    manifest = {
        "schema": "argus.xlsx.blocks.v1",
        "source_format": "xlsx",
        "source_hash": expected,
        "source_readable": True,
        "quality_state": "verified",
        "unit_count": len(blocks),
        "blocks": blocks,
        "warnings": list(entry.get("warnings") or []),
        "native_evidence": {
            "cells": len(blocks),
            "sheets": sheet_meta,
            "text_conservation": True,
            "recalc_forbidden": True,
            "engine": engine,
            "ooxml_cell_count": len(ooxml_cells),
            "ooxml_inventory_sha256": inventory_digest(ooxml_cells),
        },
    }
    return "\n\n".join(b["text"] for b in blocks), manifest
