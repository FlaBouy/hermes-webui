"""Production GET-7002D dispatch entry (imported from review_native_recovery hook)."""
from __future__ import annotations

import sys
from pathlib import Path

_RUNTIME = Path(__file__).resolve().parent / "runtime"
_PKG = Path(__file__).resolve().parent
_here = Path(__file__).resolve()
_LANE = _here.parents[2] if (_here.parents[2] / "lib").is_dir() else _here.parents[3]
for p in (_LANE / "lib", _RUNTIME, _PKG):
    sp = str(p)
    if sp not in sys.path:
        sys.path.insert(0, sp)

from get7002d_identity_r29 import is_qualified_get7002d_library_source


def run(path, state, root, entry, core_extract):
    if not is_qualified_get7002d_library_source(path, entry):
        return core_extract(path, state, _root=root)

    from get7002d_isolated_module_r29 import load_isolated_review_native_recovery
    from get7002d_staged_runtime_r29 import run_staged_core_extract
    from review_readiness import NotReady, validate_manifest
    from staged_literal_region_receipts_r29 import (
        _mechanical_gates_ready,
        apply_root_literal_receipts_to_manifest,
    )

    rnr_file = Path(__file__).resolve().parent.parent / "review_native_recovery.py"
    isolated = load_isolated_review_native_recovery(rnr_file)
    isolated_core = isolated._extract_selected_native_recovery_core

    try:
        result = run_staged_core_extract(
            isolated,
            isolated_core,
            path,
            state,
            review_root=Path(root),
            entry=entry,
        )
    except NotReady as exc:
        if exc.manifest:
            exc.manifest = apply_root_literal_receipts_to_manifest(exc.manifest, path)
            if _mechanical_gates_ready(exc.manifest):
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
    if _mechanical_gates_ready(manifest):
        validate_manifest(manifest, entry["source_hash"])
        text = "\n\n".join(p["text"] for p in manifest["pages"])
    return text, manifest
