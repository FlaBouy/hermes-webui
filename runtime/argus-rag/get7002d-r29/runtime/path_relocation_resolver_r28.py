"""Resolve immutable review asset paths via pinned relocation map (JSON bytes unchanged)."""
from __future__ import annotations

import json
from pathlib import Path


def load_relocation_map(package_root: Path) -> dict[str, str]:
    p = package_root / "path_relocation_map.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def resolve_review_path(original: str, *, package_root: Path, relocation: dict[str, str] | None = None) -> Path:
    rel_map = relocation if relocation is not None else load_relocation_map(package_root)
    rel = rel_map.get(original)
    if rel:
        return (package_root / rel).resolve()
    candidate = Path(original)
    if candidate.is_file():
        return candidate.resolve()
    raise FileNotFoundError(f"unresolved_review_asset:{original}")


def apply_relocation_to_review_doc(doc: dict, *, package_root: Path, relocation: dict[str, str]) -> dict:
    """Return shallow copy with _evidence_root and index paths resolved for runtime only."""
    out = dict(doc)
    if "_evidence_root" in out and out["_evidence_root"] in relocation:
        out["_evidence_root"] = str((package_root / relocation[out["_evidence_root"]]).resolve())
    if "packet_path" in out and out["packet_path"] in relocation:
        out["packet_path"] = str((package_root / relocation[out["packet_path"]]).resolve())
    return out
