"""Convert mechanical packet to Argus source-mixed-images.v5 for isolated extract_selected."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from layout_sources import sha256_file
from root_semantic_decision_bind import load_root_semantic_decision, verify_decision_receipt

NINE_REVISIONS_PROFILE = "nine-revisions-native-recovery-isolated-v1"
REVIEWS = Path(__file__).resolve().parents[1] / "state" / "layout-cohort" / "native-page-reviews"


def _argus_draw_format(
    asset: dict[str, Any],
    draw: dict[str, Any],
    *,
    stream_palette: dict[str, tuple[int | None, str | None]] | None = None,
) -> str:
    stream = draw.get("source_stream_sha256")
    if draw.get("image_mask") or asset.get("image_mask"):
        return "stencil"
    fam = draw.get("colorspace_family")
    if fam == "/DeviceGray":
        return "gray"
    if fam in ("/Indexed", "/ICCBased") and stream_palette and stream and stream in stream_palette:
        return "indexed"
    if fam == "/Indexed" or draw.get("source_format") == "indexed":
        if stream and stream_palette and stream in stream_palette:
            return "indexed"
    if draw.get("bpc") == 1 and fam in (None, "None"):
        return "stencil"
    return "gray"


def _normalize_base(draw: dict[str, Any]) -> str | None:
    base = draw.get("colorspace_base")
    if base is None:
        return None
    if isinstance(base, str) and base.startswith("/"):
        return base.split("[", 1)[0]
    if isinstance(base, str) and "ICCBased" in base:
        return "/ICCBased"
    return str(base)[:64]


def convert_packet_to_argus_v5(
    packet: dict[str, Any],
    *,
    pdf_path: Path,
    slug: str,
) -> tuple[Path, Path, dict[str, Any]]:
    """Return (review_json_path, evidence_root_dir, review_dict)."""
    decision = load_root_semantic_decision()
    ok, err = verify_decision_receipt(decision)
    if not ok:
        raise ValueError(f"root_semantic_decision_invalid:{err}")
    if packet.get("full_paint_proof_complete") is not True:
        raise ValueError("full_paint_proof_complete_false_cannot_convert_v5")

    evidence_root = REVIEWS
    evidence_root.mkdir(parents=True, exist_ok=True)
    prefix = slug.replace(".pdf", "").replace("05B-2-", "nr")

    stream_to_identity: dict[str, str] = {}
    assets_out: list[dict[str, Any]] = []

    for asset in packet.get("assets") or []:
        if not asset.get("mechanical_decode_pass"):
            raise ValueError(f"asset_not_mechanical_decode_pass:{asset.get('stream_sha256')}")
        files = asset.get("files") or {}
        pop = files.get("source_poppler")
        pdfium = files.get("source_pdfium")
        if not pop or not pdfium:
            raise ValueError("missing_engine_pngs")
        identity = asset.get("pixel_identity_pdfium") or asset.get("pixel_identity_poppler")
        if not identity or not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise ValueError("invalid_pixel_identity")
        stream_to_identity[asset["stream_sha256"]] = identity
        tag = asset["stream_sha256"][:12]
        pop_name = f"{prefix}-{tag}-poppler.png"
        pdf_name = f"{prefix}-{tag}-pdfium.png"
        shutil.copy2(pop["path"], evidence_root / pop_name)
        shutil.copy2(pdfium["path"], evidence_root / pdf_name)
        pop_sha = sha256_file(evidence_root / pop_name)
        pdf_sha = sha256_file(evidence_root / pdf_name)
        assets_out.append(
            {
                "identity": identity,
                "decoded": pdf_name,
                "decoded_sha256": pdf_sha,
                "independent": pop_name,
                "independent_sha256": pop_sha,
                "source_pdfium": pdf_name,
                "source_pdfium_sha256": pdf_sha,
                "source_poppler": pop_name,
                "source_poppler_sha256": pop_sha,
                "root_semantic_decision": decision.get("decision"),
                "root_bounded_semantic_observation": asset.get("root_bounded_semantic_observation"),
            }
        )

    draws_out: list[dict[str, Any]] = []
    stream_palette: dict[str, tuple[int | None, str | None]] = {}
    for draw in packet.get("draws") or []:
        st = draw.get("source_stream_sha256")
        if st and draw.get("source_palette_sha256"):
            stream_palette[st] = (draw.get("palette_hival"), draw["source_palette_sha256"])

    stream_assets = {a["stream_sha256"]: a for a in packet.get("assets") or []}

    for draw in packet.get("draws") or []:
        stream = draw.get("source_stream_sha256") or draw.get("stream_sha256")
        ident = stream_to_identity.get(stream or "")
        if not ident:
            continue
        rep = stream_assets.get(stream or {}, {})
        fmt = _argus_draw_format(rep, draw, stream_palette=stream_palette)
        row = {
            "pdf_page": draw["pdf_page"],
            "identity": ident,
            "draw_kind": draw["draw_kind"],
            "resource": draw.get("resource"),
            "inline_ordinal": draw.get("inline_ordinal"),
            "matrix": draw["matrix"],
            "width": draw["width"],
            "height": draw["height"],
            "bpc": draw["bpc"],
            "colorspace_family": draw.get("colorspace_family") if draw.get("colorspace_family") != "None" else "None",
            "colorspace_base": _normalize_base(draw),
            "source_stream_sha256": stream,
            "source_settings_sha256": draw["source_settings_sha256"],
            "source_format": fmt,
            "page_image_do_ordinal": draw.get("page_image_do_ordinal", draw.get("paint_sequence_index", 0)),
            "paint_state_at_draw": draw.get("paint_state_at_draw"),
            "paint_proof_blockers_at_draw": draw.get("paint_proof_blockers_at_draw"),
            "paint_proof_qualified": draw.get("paint_proof_qualified"),
            "image_mask": draw.get("image_mask"),
            "has_mask": draw.get("has_mask"),
            "has_decode": draw.get("has_decode"),
            "decode_array": draw.get("decode_array"),
            "nine_revisions_profile": NINE_REVISIONS_PROFILE,
        }
        if fmt == "indexed":
            pal = stream_palette.get(stream or ("", ""))
            row["palette_hival"] = draw.get("palette_hival") if draw.get("palette_hival") is not None else (pal[0] if pal else None)
            row["source_palette_sha256"] = draw.get("source_palette_sha256") or (pal[1] if pal else None)
            row["colorspace_family"] = "/Indexed"
            if not row.get("source_palette_sha256"):
                fmt = "stencil" if draw.get("image_mask") else row.get("source_format", "indexed")
                row["source_format"] = fmt
        draws_out.append(row)

    reviewed_at = decision.get("at") or datetime.now(timezone.utc).isoformat()
    review = {
        "schema": "argus.source-mixed-images.v5",
        "nine_revisions_profile": NINE_REVISIONS_PROFILE,
        "source_path": str(pdf_path.resolve()),
        "source_hash": packet["source_hash"],
        "page_count": packet.get("page_count", 1),
        "reviewer_kind": "codex_independent_source_image_decode_review",
        "reviewed_at": reviewed_at,
        "root_semantic_decision_ref": "work/root-nine-61-assets-semantic-decision.json",
        "root_semantic_decision": decision.get("decision"),
        "production_promotion_authorized": False,
        "assets": assets_out,
        "draws": draws_out,
    }
    review_path = REVIEWS / f"{slug}-source-mixed-images.v5.json"
    review["_evidence_root"] = str(evidence_root.resolve())
    review_path.write_text(json.dumps(review, indent=2) + "\n", encoding="utf-8")
    return review_path, evidence_root, review
