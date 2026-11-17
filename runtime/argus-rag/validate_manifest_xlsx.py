"""Strict XLSX manifest validation bound to exact OOXML source bytes."""
from __future__ import annotations

from pathlib import Path

from review_readiness import NotReady, usable
from xlsx_cell_inventory import inventory_from_ooxml, inventory_digest, source_bytes_sha256, canonical_cell_render_text


def xlsx_block_location_valid(block) -> bool:
    return (
        block.get("source_format") == "xlsx"
        and isinstance(block.get("source_locator"), str)
        and bool(block.get("source_locator"))
    )


def _item_matches_cell(item: dict, cell: dict, *, canonical_text: str) -> bool:
    return (
        item.get("source_locator") == cell.get("_loc")
        and item.get("cell_formula") == cell.get("cell_formula")
        and item.get("cell_cached_value") == cell.get("cell_cached_value")
        and item.get("cached_error_literal") == cell.get("cached_error_literal")
        and item.get("raw_v") == cell.get("raw_v")
        and item.get("cell_type") == cell.get("cell_type")
        and item.get("text") == canonical_text
    )


def validate_manifest_xlsx(manifest, source_hash, *, source_path: Path | None = None):
    if source_path is None:
        raise NotReady("XLSX validation requires explicit source_path", manifest=manifest)
    if manifest.get("schema") != "argus.xlsx.blocks.v1":
        raise NotReady("Not an XLSX blocks manifest", manifest=manifest)
    if manifest.get("source_hash") != source_hash or not manifest.get("source_readable"):
        raise NotReady("XLSX source identity/readability is unproven", manifest=manifest)
    if manifest.get("source_format") != "xlsx" or manifest.get("quality_state") != "verified":
        raise NotReady("XLSX requires verified format", manifest=manifest)
    blocks = manifest.get("blocks") or []
    count = manifest.get("unit_count")
    if type(count) is not int or count < 1 or len(blocks) != count:
        raise NotReady("XLSX block coverage is incomplete", manifest=manifest)
    evidence = manifest.get("native_evidence") or {}
    if evidence.get("recalc_forbidden") is not True or evidence.get("text_conservation") is not True:
        raise NotReady("XLSX provenance flags missing", manifest=manifest)
    if not source_path.is_file():
        raise NotReady("XLSX source file missing for validation", manifest=manifest)
    if source_bytes_sha256(source_path) != source_hash:
        raise NotReady("XLSX source bytes drift", manifest=manifest)
    live = inventory_from_ooxml(source_path)
    inv_sha = inventory_digest(live)
    if evidence.get("ooxml_cell_count") != len(live) or evidence.get("ooxml_inventory_sha256") != inv_sha:
        raise NotReady("XLSX OOXML inventory binding drift", manifest=manifest)
    if len(blocks) != len(live):
        raise NotReady("XLSX block count must biject with OOXML inventory", manifest=manifest)
    locators = [b["source_locator"] for b in blocks]
    if len(set(locators)) != len(locators):
        raise NotReady("XLSX duplicate locators in manifest", manifest=manifest)
    if set(locators) != set(live.keys()):
        raise NotReady("XLSX locator set mismatch vs OOXML", manifest=manifest)
    warnings = manifest.get("warnings")
    if warnings is None or not isinstance(warnings, list):
        raise NotReady("XLSX source warnings missing", manifest=manifest)
    for block in blocks:
        if not xlsx_block_location_valid(block) or block.get("quality_state") != "verified":
            raise NotReady("XLSX block provenance incomplete", manifest=manifest)
        if not usable(block.get("text")):
            raise NotReady("XLSX block empty", manifest=manifest)
        items = block.get("items") or []
        if len(items) != 1:
            raise NotReady("XLSX items must be single cell record", manifest=manifest)
        loc = block["source_locator"]
        cell = dict(live[loc])
        cell["_loc"] = loc
        item = items[0]
        canonical = usable(canonical_cell_render_text(cell))
        if usable(block.get("text")) != canonical:
            raise NotReady("XLSX block text does not match OOXML canonical render", manifest=manifest)
        if not _item_matches_cell(item, cell, canonical_text=canonical):
            raise NotReady("XLSX block/item does not match OOXML cell", manifest=manifest)


def validate_manifest_extended(manifest, source_hash, base_validate, *, source_path: Path | None = None):
    if manifest.get("schema") == "argus.xlsx.blocks.v1":
        return validate_manifest_xlsx(manifest, source_hash, source_path=source_path)
    return base_validate(manifest, source_hash)
