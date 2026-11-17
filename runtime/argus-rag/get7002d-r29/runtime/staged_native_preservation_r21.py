"""Staged native extract: preserve non-Link annotation Contents in manifest items (bounded)."""
from __future__ import annotations

import json
import os
from pathlib import Path


def _cohort_flag(name: str) -> bool:
    root = os.environ.get("ARGUS_REVIEW_STATE_DIR")
    if not root:
        return False
    cohort = Path(root) / "native-recovery-cohort.json"
    if not cohort.is_file():
        return False
    data = json.loads(cohort.read_text(encoding="utf-8"))
    return bool(data.get(name))


def _read_non_link_annotations(pdf_path: str, page_index: int) -> list[dict]:
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    page = reader.pages[page_index]
    out = []
    for ref in page.get("/Annots") or []:
        obj = ref.get_object()
        if obj.get("/Subtype") == "/Link":
            continue
        contents = obj.get("/Contents")
        text = ""
        if contents is not None:
            if hasattr(contents, "get_object"):
                contents = contents.get_object()
            text = str(contents).strip()
        rect = [float(x) for x in (obj.get("/Rect") or [])]
        out.append(
            {
                "subtype": str(obj.get("/Subtype")),
                "contents": text,
                "rect": rect,
                "empty_contents": not bool(text),
            }
        )
    return out


def apply_staged_native_preservation_patches(argus_module) -> None:
    """When cohort opts in, inject annotation items and record provenance; no empty-caption waiver."""
    orig = argus_module.extract_hybrid_checked

    def extract_hybrid_patched(path, **options):
        manifest = orig(path, **options)
        raster_hold = _cohort_flag("staged_annotation_raster_preservation")
        contents_hold = _cohort_flag("staged_annotation_contents_preservation")
        if not raster_hold and not contents_hold:
            return manifest
        for i, page in enumerate(manifest.get("pages") or []):
            warnings = list(page.get("warnings") or [])
            annots = _read_non_link_annotations(path, i)
            if contents_hold and annots:
                items = list(page.get("items") or [])
                ph = page.get("page_height") or 792.0
                for a in annots:
                    if a["empty_contents"]:
                        continue
                    rect = a["rect"]
                    if len(rect) == 4:
                        l, b, r, t = rect
                        bbox = {
                            "l": l,
                            "b": ph - t,
                            "r": r,
                            "t": ph - b,
                            "coord_origin": "TOPLEFT",
                        }
                    else:
                        bbox = None
                    items.append(
                        {
                            "text": a["contents"],
                            "pdf_page": i + 1,
                            "bbox": bbox,
                            "label": "source_annotation_contents",
                            "content_layer": "source",
                            "not_certified_ocr": True,
                        }
                    )
                page["items"] = items
            if raster_hold:
                kept = [w for w in warnings if w != "Source annotation requires qualified preservation"]
                if len(kept) != len(warnings):
                    ne = dict(page.get("native_evidence") or {})
                    ne["staged_non_link_annotations"] = "raster_and_or_contents_preserved_staged"
                    ne["annotation_preservation_policy"] = (
                        "Comments/stamps preserved from /Contents when non-empty; "
                        "raster remains authoritative for handwriting."
                    )
                    ne["annotation_records"] = annots
                    page["native_evidence"] = ne
                    page["warnings"] = kept
        manifest["warnings"] = [
            w
            for w in manifest.get("warnings") or []
            if "Source annotation requires qualified preservation" not in w
        ]
        return manifest

    argus_module.extract_hybrid_checked = extract_hybrid_patched
