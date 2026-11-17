"""Layout cohort sources pinned from Root library audit (3 clean layout PDFs only)."""
from __future__ import annotations

import json
import hashlib
from pathlib import Path
from typing import Any

WORK_ROOT = Path(__file__).resolve().parents[2]
WORK_HANDOFF = WORK_ROOT.parent.parent
AUDIT_PATH = WORK_HANDOFF / "root-nine-registry-only-library-audit.json"
LIB_ROOT = Path("/Users/rick/Mounts/RAG_Pool/Library")

LAYOUT_THREE_SUFFIXES = (
    "05B-2-0050.pdf",
    "05B-2-0049.pdf",
    "05B-2-0052.pdf",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def layout_audit_rows() -> list[dict[str, Any]]:
    audit = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    out = []
    for row in audit.get("rows") or []:
        src = str(row.get("source") or "")
        if any(src.endswith(s) for s in LAYOUT_THREE_SUFFIXES):
            out.append(row)
    return out


def library_pdf(source: str) -> Path:
    return LIB_ROOT / source
