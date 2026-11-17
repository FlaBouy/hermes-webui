"""OOXML cell inventory from exact source bytes (no recalc). Shared by extract + validate."""
from __future__ import annotations

import hashlib
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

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


def source_bytes_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _error_literal_from_raw(raw: str) -> str:
    """Preserve OOXML error cell literals; map numeric codes only when not a literal."""
    if raw.startswith("#") or raw in ERROR_BY_CODE.values():
        return raw
    if raw.isdigit() and raw in ERROR_BY_CODE:
        return ERROR_BY_CODE[raw]
    return raw


def _decode_cell_value(cell: ET.Element, shared: list[str]) -> tuple[object | None, str | None, str | None, str | None]:
    """Return (cached_display, cached_error_literal, raw_v_text, raw_type)."""
    cell_type = cell.get("t")
    value_el = cell.find(f"{MAIN}v")
    inline = cell.find(f"{MAIN}is")
    raw = value_el.text if value_el is not None and value_el.text is not None else None
    if cell_type == "s" and raw is not None:
        try:
            return shared[int(raw)], None, raw, cell_type
        except (ValueError, IndexError) as exc:
            raise ValueError("XLSX shared string index invalid") from exc
    if cell_type == "inlineStr" and inline is not None:
        t = inline.find(f".//{MAIN}t")
        text = t.text if t is not None else ""
        return text, None, text, cell_type
    if cell_type == "e" and raw is not None:
        err = _error_literal_from_raw(raw)
        return err, err, raw, cell_type
    if cell_type == "str" and raw is not None:
        return raw, None, raw, cell_type
    if cell_type == "b" and raw is not None:
        return raw == "1", None, raw, cell_type
    if raw is not None:
        return raw, None, raw, cell_type
    return None, None, None, cell_type


def inventory_from_ooxml(path: Path) -> dict[str, dict]:
    """All formula/value cells keyed by Sheet!A1 from zip OOXML (authoritative bytes)."""
    cells: dict[str, dict] = {}
    with zipfile.ZipFile(path) as package:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in package.namelist():
            root = ET.fromstring(package.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{MAIN}si"):
                texts = [t.text or "" for t in si.findall(f".//{MAIN}t")]
                shared.append("".join(texts))
        wb = ET.fromstring(package.read("xl/workbook.xml"))
        sheets = []
        for sh in wb.findall(f"{MAIN}sheets/{MAIN}sheet"):
            sheets.append((sh.get("name") or "Sheet", sh.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in package.namelist():
            rel_root = ET.fromstring(package.read("xl/_rels/workbook.xml.rels"))
            for rel in rel_root:
                rels[rel.get("Id")] = rel.get("Target")
        for sheet_name, rid in sheets:
            target = rels.get(rid)
            if not target:
                continue
            sheet_path = "xl/" + target.lstrip("/")
            if sheet_path not in package.namelist():
                continue
            sheet_root = ET.fromstring(package.read(sheet_path))
            for row in sheet_root.findall(f".//{MAIN}sheetData/{MAIN}row"):
                for cell in row.findall(f"{MAIN}c"):
                    ref = cell.get("r")
                    if not ref:
                        continue
                    formula_el = cell.find(f"{MAIN}f")
                    formula = formula_el.text if formula_el is not None else None
                    cached, cached_error, raw_v, raw_type = _decode_cell_value(cell, shared)
                    if formula is None and cached is None:
                        continue
                    loc = f"{sheet_name}!{ref}"
                    cells[loc] = {
                        "cell_formula": formula,
                        "cell_cached_value": cached,
                        "cached_error_literal": cached_error,
                        "raw_v": raw_v,
                        "cell_type": raw_type,
                    }
    return cells


def inventory_digest(cells: dict[str, dict]) -> str:
    payload = sorted((k, cells[k]) for k in cells)
    return hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()


def canonical_cell_render_text(cell: dict) -> str:
    """Authoritative display text for a single OOXML inventory cell record."""
    formula = cell.get("cell_formula")
    cached = cell.get("cell_cached_value")
    parts: list[str] = []
    if formula is not None:
        parts.append(f"formula={formula}")
    if cached is not None and cached != formula:
        parts.append(f"cached={cached}")
    if not parts and cached is not None:
        parts.append(f"value={cached}")
    return " ".join(parts)
