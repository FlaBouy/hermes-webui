"""Nine-revisions R27 integrated extract (isolated module; no live Argus mutation)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_RUNTIME = Path(__file__).resolve().parent / "runtime"


def run(path, state, root, entry, core_extract):
    from review_readiness import NotReady, validate_manifest

    rnr_file = Path(__file__).resolve().parent.parent / "review_native_recovery.py"
    for p in (_RUNTIME, Path(__file__).resolve().parent):
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)

    from nr27_isolated_module import load_isolated_review_native_recovery
    from nr27_staged_runtime import run_nr27_staged_core_extract

    isolated = load_isolated_review_native_recovery(rnr_file)
    isolated_core = isolated._extract_selected_native_recovery_core

    try:
        result = run_nr27_staged_core_extract(
            isolated,
            isolated_core,
            path,
            state,
            review_root=Path(root),
            entry=entry,
        )
    except NotReady as exc:
        raise

    if result is None:
        return None
    text, manifest = result
    validate_manifest(manifest, entry["source_hash"])
    return text, manifest
