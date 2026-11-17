"""Root manual source-fidelity decision binding (116 regions / six pages only)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

DECISION_SCHEMA = "rag.root-source-fidelity-review-decision.v1"
GET7002D_SH = "ef7e71559c470af2c71ac88d4973de564d0ee322989805644ddcb0cc4d343569"
PACKET_SHA = "34d149bd088363678a3cb57c2f8e7f887a209d1bc153fec6b94001544d0ff508"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_root_manual_source_fidelity_decision(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema") != DECISION_SCHEMA:
        raise ValueError("manual_source_fidelity_decision_schema_mismatch")
    if doc.get("reviewer") != "Root":
        raise ValueError("manual_source_fidelity_decision_not_root")
    if doc.get("source_hash") != GET7002D_SH:
        raise ValueError("manual_source_fidelity_decision_source_hash_mismatch")
    if doc.get("production_promotion_authorized") or doc.get("ingestion_authorized"):
        raise ValueError("decision_must_not_authorize_production_or_ingestion")
    idx = Path(doc["root_literal_index"])
    if not idx.is_file():
        raise ValueError("root_literal_index_missing")
    if doc.get("root_literal_index_sha256") and sha256_file(idx) != doc["root_literal_index_sha256"]:
        raise ValueError("root_literal_index_sha256_mismatch")
    if doc.get("packet_sha256") and doc["packet_sha256"] != PACKET_SHA:
        raise ValueError("packet_sha256_mismatch")
    doc["_decision_path"] = str(path.resolve())
    doc["_decision_sha256"] = sha256_file(path)
    return doc


def decision_held_pages(decision: dict) -> set[int]:
    return set(int(p) for p in decision.get("pages") or [])
