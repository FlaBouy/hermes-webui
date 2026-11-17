"""GET-7002D staged extract on an isolated review_native_recovery module instance."""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from mixed_dct_extensions import validate_mixed_draw_dct_staged_v5, verify_dct_xobject_v5
from nested_source_image_placements import apply_to_argus_module
from staged_native_preservation_r21 import apply_staged_native_preservation_patches
from staged_source_image_validation import (
    STAGED_MECHANICAL_REVIEWER,
    validate_staged_mechanical_source_image_review,
)

_PATCHABLE = (
    "qualified_source_image_placements",
    "verify_mixed_source_format_v5",
    "validate_mixed_draw_v5",
    "validate_source_image_review",
    "extract_hybrid_checked",
)


def _split_merged_review(review: dict) -> tuple[dict, dict]:
    stencil_ids = {d["identity"] for d in review["draws"] if d.get("source_format") == "stencil"}
    dct_ids = {d["identity"] for d in review["draws"] if d.get("source_format") != "stencil"}
    stencil = {
        **review,
        "schema": "argus.source-stencil-images.v4",
        "assets": [a for a in review["assets"] if a["identity"] in stencil_ids],
        "draws": [d for d in review["draws"] if d["identity"] in stencil_ids],
    }
    dct = {
        **review,
        "schema": "argus.source-mixed-images.v5",
        "assets": [a for a in review["assets"] if a["identity"] in dct_ids],
        "draws": [d for d in review["draws"] if d["identity"] in dct_ids],
    }
    for d in stencil["draws"]:
        d["_profile_schema"] = stencil["schema"]
    for d in dct["draws"]:
        d["_profile_schema"] = dct["schema"]
    spe = review.get("source_page_evidence") or []
    if spe:
        stencil_pages = {d["pdf_page"] for d in stencil["draws"]}
        dct_pages = {d["pdf_page"] for d in dct["draws"]}
        stencil["source_page_evidence"] = [r for r in spe if r.get("pdf_page") in stencil_pages]
        dct["source_page_evidence"] = [r for r in spe if r.get("pdf_page") in dct_pages]
    return stencil, dct


@contextmanager
def staged_native_extract_scope(
    rnr: Any,
    *,
    review_root: Path,
    entry: dict,
) -> Iterator[None]:
    saved: dict[str, Any] = {name: getattr(rnr, name) for name in _PATCHABLE}
    apply_to_argus_module(rnr)

    orig_verify_mixed = saved["verify_mixed_source_format_v5"]
    orig_validate_mixed_draw = saved["validate_mixed_draw_v5"]
    orig_validate_sir = saved["validate_source_image_review"]
    orig_hybrid = saved["extract_hybrid_checked"]

    def validate_mixed_draw_patched(draw):
        if draw.get("source_format") in {"gray", "cmyk"}:
            validate_mixed_draw_dct_staged_v5(draw)
            return
        return orig_validate_mixed_draw(draw)

    def verify_mixed_patched(original, settings, inline, record):
        if not inline and "/DCTDecode" in str(settings.get("/Filter", "")):
            verify_dct_xobject_v5(settings, record)
            return
        return orig_verify_mixed(original, settings, inline, record)

    def validate_sir_patched_inner(path, review):
        if review is None:
            return None
        kind = review.get("reviewer_kind")
        if kind == STAGED_MECHANICAL_REVIEWER:
            return validate_staged_mechanical_source_image_review(
                path,
                review,
                asset_identity=rnr.asset_identity,
                source_hash=rnr.source_hash,
                validate_mixed_page_evidence_v5=rnr.validate_mixed_page_evidence_v5,
                validate_stencil_draw_v4=rnr.validate_stencil_draw_v4,
                validate_mixed_draw_v5=validate_mixed_draw_patched,
            )
        if kind == "codex_independent_source_image_decode_review":
            return orig_validate_sir(path, review)
        raise ValueError("Source image review binding changed")

    def validate_sir_patched(path, review):
        if review and review.get("_merged_stencil_dct"):
            stencil, dct = _split_merged_review(review)
            p1 = validate_sir_patched_inner(path, stencil)
            p2 = validate_sir_patched_inner(path, dct)
            out = {}
            for k in set(p1) | set(p2):
                out[k] = (p1.get(k) or []) + (p2.get(k) or [])
            return out
        return validate_sir_patched_inner(path, review)

    sem_name = entry.get("staged_root_semantics_basename")
    semantics: dict = {}
    if sem_name:
        sem_path = review_root / "native-page-reviews" / sem_name
        if sem_path.is_file():
            semantics = json.loads(sem_path.read_text(encoding="utf-8")).get("semantics", {})

    def hybrid_scoped(p, asset_reviews=None, **kw):
        merged_assets = dict(asset_reviews or {})
        sh = rnr.source_hash(p)
        for ident, meta in semantics.items():
            if ident not in merged_assets:
                m = dict(meta)
                if not m.get("source_scope"):
                    m["source_scope"] = [sh]
                merged_assets[ident] = m
        return orig_hybrid(p, asset_reviews=merged_assets, **kw)

    rnr.verify_mixed_source_format_v5 = verify_mixed_patched
    rnr.validate_mixed_draw_v5 = validate_mixed_draw_patched
    rnr.validate_source_image_review = validate_sir_patched
    rnr.extract_hybrid_checked = hybrid_scoped
    apply_staged_native_preservation_patches(rnr)
    try:
        yield
    finally:
        for name, val in saved.items():
            setattr(rnr, name, val)


def run_staged_core_extract(
    rnr: Any,
    core_extract: Callable,
    path: str,
    state,
    *,
    review_root: Path,
    entry: dict,
):
    with staged_native_extract_scope(rnr, review_root=review_root, entry=entry):
        return core_extract(path, state, _root=str(review_root))
