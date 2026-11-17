"""Registry cohort read (inline GET-7002D entry; no sidecar supplement loader)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_registry_cohort(review_root: Path) -> dict[str, Any]:
    config = review_root / "native-recovery-cohort.json"
    if not config.is_file() or config.is_symlink():
        raise ValueError("missing_registry_cohort")
    if config.stat().st_size > 1024 * 1024:
        raise ValueError("registry_cohort_exceeds_cap")
    doc = json.loads(config.read_text(encoding="utf-8"))
    if doc.get("schema") != "argus.native-recovery-cohort.v1":
        raise ValueError("registry_cohort_schema_invalid")
    return doc


def resolve_registry_path(review_root: Path, ref: str | Path) -> Path:
    path = Path(ref)
    if path.is_absolute():
        return path.resolve()
    return (review_root / path).resolve()
