"""Call Argus _native_selected_without_crop with in-memory merged cohort (no ENV swap, no scope copy)."""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from native_cohort_supplement_loader_r28 import load_merged_selection_in_memory, SUPPLEMENT_BASENAME

_PATCH_LOCK = threading.RLock()
_ORIG_READ_TEXT = Path.read_text


@contextmanager
def _cohort_read_override(review_root: Path, selection: dict) -> Iterator[None]:
    cohort_path = (review_root / "native-recovery-cohort.json").resolve()
    payload = json.dumps(selection, separators=(",", ":"), ensure_ascii=False)

    def _read_text(self, encoding=None, errors=None):  # type: ignore[no-untyped-def]
        if Path(self).resolve() == cohort_path:
            return payload
        return _ORIG_READ_TEXT(self, encoding=encoding or "utf-8", errors=errors)

    with _PATCH_LOCK:
        Path.read_text = _read_text  # type: ignore[method-assign]
        try:
            yield
        finally:
            Path.read_text = _ORIG_READ_TEXT  # type: ignore[method-assign]


def selection_for_get7002d_native_extract(review_root: Path, pdf_path: str, merged: dict) -> dict:
    """In-memory scoped cohort for GET-7002D only (no unrelated live raster_assets)."""
    key = str(Path(pdf_path).resolve())
    entry = (merged.get("sources") or {})[key]
    scoped = {
        "schema": "argus.native-recovery-cohort.v1",
        "cohort_receipt": "GET-7002D R28 in-memory scoped extract; live cohort file bytes unchanged",
        "sources": {key: entry},
        "raster_assets": {},
        "reviewed_glyphs": {},
    }
    sup_path = review_root / SUPPLEMENT_BASENAME
    if sup_path.is_file():
        sup = json.loads(sup_path.read_text(encoding="utf-8"))
        if sup.get("manual_source_fidelity_decision"):
            scoped["manual_source_fidelity_decision"] = sup["manual_source_fidelity_decision"]
    return scoped


def native_selected_with_merged_supplement(
    argus_module,
    orig_native,
    path: str,
    state,
    *,
    review_root: Path,
    selection: dict,
):
    scoped = selection_for_get7002d_native_extract(review_root, path, selection)
    with _cohort_read_override(review_root, scoped):
        return orig_native(path, state, _root=str(review_root))


def apply_native_cohort_supplement_patch(argus_module) -> None:
    """Patch _native_selected_without_crop only when validated supplement + GET-7002D entry."""
    from native_cohort_supplement_loader_r28 import GET7002D_SH, SUPPLEMENT_BASENAME

    orig_native = argus_module._native_selected_without_crop
    if getattr(orig_native, "_r28_supplement_patched", False):
        return

    def _native_selected(path, state=lambda value: None, _root=None):
        import os

        root = _root or os.environ.get("ARGUS_REVIEW_STATE_DIR")
        if not root:
            return orig_native(path, state, _root)
        review_root = Path(root)
        if not (review_root / SUPPLEMENT_BASENAME).is_file():
            return orig_native(path, state, _root)
        try:
            if argus_module.source_hash(path) != GET7002D_SH:
                return orig_native(path, state, _root)
        except Exception:
            return orig_native(path, state, _root)
        selection = load_merged_selection_in_memory(review_root)
        if not selection:
            return orig_native(path, state, _root)
        entry = (selection.get("sources") or {}).get(str(Path(path).resolve()))
        if not entry or entry.get("source_hash") != GET7002D_SH:
            return orig_native(path, state, _root)
        return native_selected_with_merged_supplement(
            argus_module, orig_native, path, state, review_root=review_root, selection=selection
        )

    _native_selected._r28_supplement_patched = True  # type: ignore[attr-defined]
    argus_module._native_selected_without_crop = _native_selected
