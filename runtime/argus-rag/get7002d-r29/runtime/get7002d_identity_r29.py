"""Exact GET-7002D Library identity gate (hash + canonical path only)."""
from __future__ import annotations

from pathlib import Path

GET7002D_SH = "ef7e71559c470af2c71ac88d4973de564d0ee322989805644ddcb0cc4d343569"
GET7002D_LIBRARY_PATH = Path(
    "/Users/rick/Mounts/RAG_Pool/Library/Vendor Data/GE/GE 8000 Manuals etc/GET-7002D (1).pdf"
)


def is_qualified_get7002d_library_source(path: str, entry: dict | None) -> bool:
    if not entry:
        return False
    if entry.get("source_hash") != GET7002D_SH:
        return False
    return str(Path(path).resolve()) == str(GET7002D_LIBRARY_PATH.resolve())
