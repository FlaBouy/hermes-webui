"""R27: Root manual source-fidelity decision + qualified exporter-warning resolution."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

_RUNTIME = Path(__file__).resolve().parent
if str(_RUNTIME) not in sys.path:
    sys.path.insert(0, str(_RUNTIME))
LANE_LIB = Path(__file__).resolve().parents[2] / "lib"
if str(LANE_LIB) not in sys.path:
    sys.path.insert(0, str(LANE_LIB))

from bbox_frozen_packet_gates_r25 import geometric_bbox_glyph_coverage, held_page_bbox_gates
from registry_cohort_r29 import load_registry_cohort, resolve_registry_path
from manual_source_fidelity_decision_r27 import decision_held_pages, load_root_manual_source_fidelity_decision
from root_literal_index_r23 import html_exporter_uncovered_after_bbox_review, load_authoritative_index
from root_literal_region_receipt_r23 import (
    PACKET_SCHEMA,
    load_receipt_batches,
    packet_regions_by_page,
    page_receipt_coverage,
    source_native_resolved,
    validate_region_receipt,
)

_QUALIFIED_EXPORTER_WARNING = (
    re.compile(r"^Native glyph conservation differs between independent engines$"),
    re.compile(r"^Independent word-box disagreement in \d+ regions$"),
)


def _literal_review_config(cohort: dict, pdf_path: str) -> dict | None:
    entry = cohort.get("sources", {}).get(str(Path(pdf_path).resolve())) or {}
    return entry.get("literal_region_review") or cohort.get("literal_region_review")


def _load_frozen_packet(review: dict, review_root: Path) -> tuple[dict, str]:
    packet_path = resolve_registry_path(review_root, review["packet_path"])
    import hashlib

    h = hashlib.sha256()
    with packet_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    got = h.hexdigest()
    expected = review.get("packet_sha256")
    if expected and got != expected:
        raise ValueError("literal review packet sha256 mismatch")
    doc = json.loads(packet_path.read_text(encoding="utf-8"))
    if doc.get("schema") != PACKET_SCHEMA:
        raise ValueError("literal review packet schema mismatch")
    return doc, got


def _load_receipts(review: dict, review_root: Path) -> tuple[dict[str, dict], dict | None]:
    index_path = review.get("authoritative_index")
    if index_path:
        auth = load_authoritative_index(resolve_registry_path(review_root, index_path), review_root=review_root)
        return auth["receipts_by_id"], auth
    paths = [resolve_registry_path(review_root, p) for p in review.get("receipt_batches") or []]
    return load_receipt_batches(paths), None


def _bbox_pages_for_held(manifest: dict, pdf_path: str) -> list[dict]:
    cached = manifest.get("_cursor_bbox_variant_pages")
    if cached:
        return cached
    import review_native_recovery as rnr

    bm = rnr.extract_checked(str(pdf_path), exporter="bbox")
    manifest["_cursor_bbox_variant_pages"] = bm["pages"]
    return bm["pages"]


def _bbox_variant_page(manifest: dict, page_num: int, pdf_path: str) -> dict | None:
    pages = _bbox_pages_for_held(manifest, pdf_path)
    if page_num < 1 or page_num > len(pages):
        return None
    return pages[page_num - 1]


def _machine_exporter_snapshot(page: dict) -> dict[str, Any]:
    ne = page.get("native_evidence") or {}
    mismatches = ne.get("mismatches") or []
    failed_regions = []
    for mm in mismatches[:50]:
        if isinstance(mm, dict):
            failed_regions.append(
                {
                    "poppler_native_text": mm.get("native"),
                    "pdfium_independent_region": mm.get("independent_region"),
                }
            )
    return {
        "status": "FAILED_EXPORTER",
        "glyph_conservation": ne.get("glyph_conservation"),
        "sequence_equal": ne.get("sequence_equal"),
        "selected_exporter_before_override": ne.get("selected_exporter"),
        "word_box_mismatch_count_reported": len(mismatches),
        "sample_failed_regions": failed_regions,
        "note": "Machine pdfium text exporter disagreement retained; not rewritten as engine equality.",
    }


def _is_qualified_exporter_warning(w: str) -> bool:
    return any(p.match(w) for p in _QUALIFIED_EXPORTER_WARNING)


def _resolve_qualified_exporter_warnings(
    page: dict,
    *,
    decision: dict,
    page_gates_ok: bool,
    receipt_complete: bool,
) -> bool:
    """Move qualified glyph/wordbox warnings into diagnostics; return whether page has no warnings left."""
    if not (page_gates_ok and receipt_complete):
        return False
    ne = page.get("native_evidence") or {}
    kept: list[str] = []
    resolved: list[str] = []
    for w in page.get("warnings") or []:
        if _is_qualified_exporter_warning(w):
            resolved.append(w)
        else:
            kept.append(w)
    if not resolved:
        page["warnings"] = kept
        return len(kept) == 0
    ne["resolved_by_independent_source_review"] = {
        "root_decision_schema": decision.get("schema"),
        "root_decision_sha256": decision.get("_decision_sha256"),
        "root_decision_at": decision.get("at"),
        "resolved_exporter_disagreement_warnings": resolved,
        "machine_pdfium_text_exporter_status": (ne.get("machine_pdfium_text_exporter") or {}).get("status"),
        "source_fidelity_verified": bool(ne.get("source_fidelity_verified")),
        "not_engine_equality": True,
    }
    page["native_evidence"] = ne
    page["warnings"] = kept
    return len(kept) == 0


def _html_audit_geometrically_in_bbox(
    html_uncovered: list[dict],
    *,
    manifest: dict,
    pdf_path: str,
) -> tuple[bool, list[dict]]:
    failures = []
    for entry in html_uncovered:
        pnum = int(entry["pdf_page"])
        bbox_page = _bbox_variant_page(manifest, pnum, pdf_path)
        if not bbox_page:
            failures.append({**entry, "reason": "missing_bbox_page"})
            continue
        ok, missing = geometric_bbox_glyph_coverage(bbox_page.get("text") or "", {entry.get("poppler_native_text") or ""})
        if not ok:
            failures.append({**entry, "missing_in_bbox_text": missing})
    return len(failures) == 0, failures


def _load_decision(cohort: dict, review_root: Path) -> dict | None:
    ref = cohort.get("manual_source_fidelity_decision")
    if isinstance(ref, dict) and ref.get("path"):
        path = resolve_registry_path(review_root, ref["path"])
    elif isinstance(ref, str):
        path = resolve_registry_path(review_root, ref)
    else:
        path = review_root / "get7002d-evidence/manual-source-fidelity-decision.json"
    if not path.is_file():
        return None
    return load_root_manual_source_fidelity_decision(path)


def apply_root_literal_receipts_to_manifest(manifest: dict, pdf_path: str) -> dict:
    root = os.environ.get("ARGUS_REVIEW_STATE_DIR")
    if not root:
        return manifest
    review_root = Path(root)
    cohort = load_registry_cohort(review_root)
    review = _literal_review_config(cohort, pdf_path)
    if not review:
        return manifest
    decision = _load_decision(cohort, review_root)
    if not decision:
        manifest.setdefault("warnings", []).append("missing_root_manual_source_fidelity_decision")
        return manifest

    packet, packet_sha = _load_frozen_packet(review, review_root)
    source_hash = cohort.get("sources", {}).get(str(Path(pdf_path).resolve()), {}).get("source_hash") or manifest.get(
        "source_hash"
    )
    if source_hash != decision.get("source_hash"):
        manifest.setdefault("warnings", []).append("manual_source_fidelity_decision_source_hash_mismatch")
        return manifest

    held = decision_held_pages(decision) & set(int(x) for x in review.get("held_pages") or [])
    by_page = packet_regions_by_page(packet)
    all_regions = [r for rs in by_page.values() for r in rs]
    receipts, auth_meta = _load_receipts(review, review_root)

    total_need = 0
    total_resolved = 0
    per_page: dict[str, Any] = {}
    all_bbox_gates_ok = True
    all_held_pages_clear = True

    for page in manifest.get("pages") or []:
        pnum = int(page["pdf_page"])
        if pnum not in held:
            continue
        regions = by_page.get(pnum) or []
        cov = page_receipt_coverage(
            regions,
            receipts,
            source_hash=source_hash,
            packet_schema=PACKET_SCHEMA,
            packet_sha256=packet_sha,
            review_root=review_root,
        )
        per_page[str(pnum)] = cov
        total_need += cov["regions_needing_receipt"]
        total_resolved += cov["regions_resolved"]

        machine = _machine_exporter_snapshot(page)
        ne = dict(page.get("native_evidence") or {})
        ne["machine_pdfium_text_exporter"] = machine
        bbox_page = _bbox_variant_page(manifest, pnum, pdf_path)
        bbox_text = (bbox_page or {}).get("text") or ""
        gates = held_page_bbox_gates(
            pdf_path=str(pdf_path),
            page_num=pnum,
            packet_regions=regions,
            receipts_by_id=receipts,
            bbox_page_text=bbox_text,
        )
        if not gates["gates_ok"]:
            all_bbox_gates_ok = False
        ne["bbox_frozen_packet_gates_r25"] = gates
        ne["root_literal_region_review"] = {
            "review_exporter": "bbox",
            "packet_sha256": packet_sha,
            "regions_needing_receipt": cov["regions_needing_receipt"],
            "regions_resolved": cov["regions_resolved"],
            "receipt_complete": cov["complete"],
            "errors": cov["errors"][:20],
        }
        if auth_meta:
            ne["root_authoritative_index"] = {
                "reviewed_at": auth_meta["index"].get("reviewed_at"),
                "actual_pngs_viewed": auth_meta["index"].get("actual_pngs_viewed"),
                "limitations": auth_meta.get("limitations"),
            }
        page["native_evidence"] = ne

        if cov["complete"] and gates["gates_ok"] and bbox_page:
            page["text"] = bbox_page["text"]
            page["items"] = bbox_page["items"]
            page["extraction_method"] = bbox_page.get("extraction_method", "") + "+root_bbox_source_literals"
            ne["selected_exporter"] = "bbox"
            ne["source_fidelity_verified"] = True
            ne["source_fidelity_basis"] = "root_manual_source_fidelity_decision_r27"
            ne["glyph_conservation"] = machine["glyph_conservation"]
            ne["sequence_equal"] = machine["sequence_equal"]
            page["native_evidence"] = ne

        page_clear = _resolve_qualified_exporter_warnings(
            page,
            decision=decision,
            page_gates_ok=gates["gates_ok"],
            receipt_complete=cov["complete"],
        )
        if not page_clear:
            all_held_pages_clear = False
        elif cov["complete"] and gates["gates_ok"]:
            page["quality_state"] = "verified"

        digests = []
        for region in regions:
            rec = receipts.get(region["region_id"])
            if rec and source_native_resolved(rec):
                ok, _ = validate_region_receipt(
                    rec,
                    region=region,
                    source_hash=source_hash,
                    packet_schema=PACKET_SCHEMA,
                    packet_sha256=packet_sha,
                    review_root=review_root,
                )
                if ok:
                    digests.append(rec.get("region_id"))
        if digests:
            page["native_evidence"]["root_literal_receipt_region_ids"] = digests

    index_complete = total_need > 0 and total_resolved == total_need
    html_uncovered: list[dict] = []
    html_geometric_ok = False
    html_geo_failures: list[dict] = []
    if index_complete:
        html_uncovered = html_exporter_uncovered_after_bbox_review(
            pdf_path,
            sorted(held),
            receipts_by_id=receipts,
            packet_regions=all_regions,
        )
        html_geometric_ok, html_geo_failures = _html_audit_geometrically_in_bbox(
            html_uncovered,
            manifest=manifest,
            pdf_path=pdf_path,
        )

    mechanical_ok = (
        index_complete
        and all_bbox_gates_ok
        and (len(html_uncovered) == 0 or html_geometric_ok)
        and all_held_pages_clear
    )

    manifest["root_manual_source_fidelity_r27"] = {
        "decision_sha256": decision.get("_decision_sha256"),
        "decision_path": decision.get("_decision_path"),
        "mechanical_gates_ok": mechanical_ok,
        "qualified_exporter_warnings_resolved_on_held_pages": all_held_pages_clear,
        "production_promotion_authorized": False,
        "limitations": list(decision.get("required_remaining_gates") or []),
    }

    manifest["root_literal_region_review_summary"] = {
        "held_pages": sorted(held),
        "total_regions_needing_receipt": total_need,
        "total_regions_resolved": total_resolved,
        "index_complete": index_complete,
        "per_page": per_page,
        "review_exporter": "bbox",
        "bbox_frozen_gates_all_held_ok": all_bbox_gates_ok,
        "html_exporter_uncovered_glyphs": html_uncovered,
        "html_audit_geometric_in_bbox": html_geometric_ok,
        "html_audit_geometric_failures": html_geo_failures,
        "bbox_path_covers_html_exporter": len(html_uncovered) == 0 or html_geometric_ok,
        "limitations": (auth_meta or {}).get("limitations") if auth_meta else None,
    }

    doc_warnings = [w for w in (manifest.get("warnings") or []) if not str(w).startswith("page")]

    if mechanical_ok:
        verified = sum(1 for p in manifest.get("pages") or [] if p.get("quality_state") == "verified")
        if verified == manifest.get("page_count") and not doc_warnings:
            manifest["quality_state"] = "verified"

    manifest["warnings"] = doc_warnings + [
        f"page{p['pdf_page']}: {w}" for p in manifest.get("pages") or [] for w in p.get("warnings", [])
    ]
    if manifest.get("machine_verification"):
        manifest["machine_verification"]["root_literal_regions_resolved"] = total_resolved
        manifest["machine_verification"]["root_literal_regions_required"] = total_need
        manifest["machine_verification"]["source_fidelity_index_complete"] = index_complete
        manifest["machine_verification"]["bbox_frozen_gates_all_held_ok"] = all_bbox_gates_ok
        manifest["machine_verification"]["manual_source_fidelity_r27"] = mechanical_ok
    return manifest


def _mechanical_gates_ready(manifest: dict) -> bool:
    r27 = manifest.get("root_manual_source_fidelity_r27") or {}
    summary = manifest.get("root_literal_region_review_summary") or {}
    return bool(r27.get("mechanical_gates_ok")) and bool(summary.get("index_complete"))


def apply_literal_receipt_patch(argus_module) -> None:
    from review_readiness import NotReady, validate_manifest

    orig = argus_module.extract_selected

    def extract_selected(path, state=lambda value: None, *args, **kwargs):
        root = os.environ.get("ARGUS_REVIEW_STATE_DIR")
        cohort_path = Path(root) / "native-recovery-cohort.json" if root else None
        entry = None
        if root:
            cohort = load_review_state_cohort(Path(root))
            entry = cohort.get("sources", {}).get(str(Path(path).resolve()))
        try:
            result = orig(path, state, *args, **kwargs)
        except NotReady as exc:
            if exc.manifest:
                exc.manifest = apply_root_literal_receipts_to_manifest(exc.manifest, path)
                if entry and _mechanical_gates_ready(exc.manifest):
                    try:
                        validate_manifest(exc.manifest, entry["source_hash"])
                        text = "\n\n".join(p["text"] for p in exc.manifest["pages"])
                        return text, exc.manifest
                    except NotReady:
                        pass
            raise
        if result is None:
            return None
        text, manifest = result
        manifest = apply_root_literal_receipts_to_manifest(manifest, path)
        return text, manifest

    argus_module.extract_selected = extract_selected
