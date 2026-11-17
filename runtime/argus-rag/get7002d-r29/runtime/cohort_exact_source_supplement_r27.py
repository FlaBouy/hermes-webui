"""Merge GET-7002D exact-source supplement into cohort view (live 225-source cap preserved)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SUPPLEMENT_BASENAME = "get7002d-exact-source-cohort-r27.json"
LIVE_COHORT_CAP_BYTES = 1048576
LIBRARY_PDF = Path(
    "/Users/rick/Mounts/RAG_Pool/Library/Vendor Data/GE/GE 8000 Manuals etc/GET-7002D (1).pdf"
)
GET7002D_SH = "ef7e71559c470af2c71ac88d4973de564d0ee322989805644ddcb0cc4d343569"


def load_review_state_cohort(review_root: Path) -> dict[str, Any]:
    base = json.loads((review_root / "native-recovery-cohort.json").read_text(encoding="utf-8"))
    sup = review_root / SUPPLEMENT_BASENAME
    if sup.is_file():
        extra = json.loads(sup.read_text(encoding="utf-8"))
        for k, v in (extra.get("sources") or {}).items():
            base.setdefault("sources", {})[k] = v
        for key in ("literal_region_review", "manual_source_fidelity_decision", "path_relocation_map"):
            if key in extra and key not in base:
                base[key] = extra[key]
    return base


def resolve_pdf_path_for_hash(cohort: dict, source_hash: str) -> Path | None:
    for path_str, entry in (cohort.get("sources") or {}).items():
        if entry.get("source_hash") == source_hash:
            p = Path(path_str)
            if p.is_file():
                return p
    if LIBRARY_PDF.is_file() and source_hash == GET7002D_SH:
        return LIBRARY_PDF
    return None


def cohort_byte_size(doc: dict) -> int:
    return len(json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
