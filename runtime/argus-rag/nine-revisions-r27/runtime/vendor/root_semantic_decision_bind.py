"""Bind Root bounded semantic decision (not machine paint proof)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

WORK_ROOT = Path(__file__).resolve().parents[4]
DECISION_PATH = WORK_ROOT / "root-nine-61-assets-semantic-decision.json"
REVIEW_PATH = WORK_ROOT / "root-nine-61-assets-semantic-review.json"


def load_root_semantic_decision() -> dict[str, Any]:
    if not DECISION_PATH.is_file():
        return {}
    return json.loads(DECISION_PATH.read_text(encoding="utf-8"))


def verify_decision_receipt(decision: dict[str, Any]) -> tuple[bool, str | None]:
    if not decision:
        return False, "decision_file_missing"
    receipt = decision.get("review_receipt")
    if not receipt:
        return False, "review_receipt_missing"
    path = Path(str(receipt))
    if not path.is_file():
        return False, "review_receipt_not_found"
    from layout_sources import sha256_file

    live = sha256_file(path)
    expected = decision.get("review_receipt_sha256")
    if expected and live != expected:
        return False, "review_receipt_sha256_mismatch"
    return True, None


def attach_root_decision_to_asset(asset: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
    ok, err = verify_decision_receipt(decision)
    asset["root_semantic_decision_bound"] = ok and asset.get("root_semantic_bound")
    asset["root_semantic_decision"] = decision.get("decision") if ok else None
    asset["root_semantic_decision_at"] = decision.get("at") if ok else None
    asset["root_semantic_acceptance"] = bool(
        ok
        and asset.get("root_semantic_bound")
        and decision.get("decision") == "accept_exact61_decoded_assets_as_nontextual_graphics"
    )
    asset["root_semantic_decision_scope"] = decision.get("allowed_scope")
    asset["root_semantic_decision_remaining"] = list(decision.get("requirements_remaining") or [])
    asset["production_promotion_authorized"] = bool(decision.get("production_promotion_authorized"))
    asset["ingestion_authorized"] = bool(decision.get("ingestion_authorized"))
    if not ok:
        asset["root_semantic_decision_error"] = err
    asset["semantic_state"] = (
        "root_bounded_nontextual_graphics_decision_pinned"
        if asset["root_semantic_acceptance"]
        else "held_pending_root_decision_or_binding"
    )
    return asset


def decision_summary_for_review(decision: dict[str, Any]) -> dict[str, Any]:
    ok, err = verify_decision_receipt(decision)
    return {
        "root_semantic_decision_path": str(DECISION_PATH),
        "root_semantic_decision_sha256": None,
        "decision": decision.get("decision"),
        "at": decision.get("at"),
        "review_receipt_sha256": decision.get("review_receipt_sha256"),
        "receipt_verified": ok,
        "receipt_verify_error": err,
        "allowed_scope": decision.get("allowed_scope"),
        "requirements_remaining": list(decision.get("requirements_remaining") or []),
        "production_promotion_authorized": bool(decision.get("production_promotion_authorized")),
        "ingestion_authorized": bool(decision.get("ingestion_authorized")),
        "whole_source_admitted": bool(decision.get("whole_source_admitted")),
        "not_placed_paint_proof": True,
        "not_machine_proof_certification": True,
    }
